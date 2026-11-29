"""SQLite transactions, replay-safe requests, review state and audit trail."""
import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from engine import CATALOG, RuleError, apply, describe, initial, normalize, parse, proposal_text, say, totals

class Conflict(ValueError):
    pass

def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def dump(v):
    return json.dumps(v, ensure_ascii=False, separators=(',',':'), sort_keys=True)

class Store:
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS cards(
              id TEXT PRIMARY KEY, label TEXT NOT NULL, created TEXT NOT NULL,
              version INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL, pending TEXT
            );
            CREATE TABLE IF NOT EXISTS events(
              id INTEGER PRIMARY KEY, card TEXT NOT NULL REFERENCES cards(id),
              version INTEGER NOT NULL, at TEXT NOT NULL, kind TEXT NOT NULL,
              summary TEXT NOT NULL, before_state TEXT NOT NULL, after_state TEXT NOT NULL,
              undone INTEGER NOT NULL DEFAULT 0, UNIQUE(card,version)
            );
            CREATE TABLE IF NOT EXISTS receipts(
              card TEXT NOT NULL REFERENCES cards(id), request_id TEXT NOT NULL,
              fingerprint TEXT NOT NULL, reply TEXT NOT NULL, PRIMARY KEY(card,request_id)
            );
            """)

    @contextmanager
    def db(self, write=False):
        c=sqlite3.connect(self.path, timeout=5)
        c.row_factory=sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        try:
            c.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def create(self, label):
        if not isinstance(label,str) or not 1<=len(label.strip())<=60 or any(ord(ch)<32 for ch in label):
            raise ValueError('Enter a job label of 1–60 characters.')
        with self.db(True) as c:
            card=uuid.uuid4().hex
            c.execute('INSERT INTO cards (id,label,created,state) VALUES (?,?,?,?)',(card,label.strip(),stamp(),dump(initial())))
            return self._view(c,card)

    def list(self):
        with self.db() as c:
            return [dict(r) for r in c.execute('SELECT id,label,created,version FROM cards ORDER BY rowid DESC LIMIT 250')]

    def _row(self,c,card):
        r=c.execute('SELECT * FROM cards WHERE id=?',(card,)).fetchone()
        if r is None: raise KeyError('Job card not found.')
        return r

    def _view(self,c,card):
        r=self._row(c,card); s=json.loads(r['state'])
        events=[dict(e) for e in c.execute('SELECT id,version,at,kind,summary,undone FROM events WHERE card=? ORDER BY id DESC LIMIT 20',(card,))]
        pending=json.loads(r['pending']) if r['pending'] else None
        langs=['en-IN','te-IN']
        return {'id':card,'label':r['label'],'created':r['created'],'version':r['version'],
                'items':[{'id':k,'en':CATALOG[k][0],'te':CATALOG[k][1],'paise':v} for k,v in s['items'].items()],
                **totals(s),'finalized':s['finalized'],'readback':{l:say(s,l) for l in langs},
                'pending':{'id':pending['id'],'summary':pending['summary'],'speech':{l:proposal_text(pending['actions'],l) for l in langs}} if pending else None,'events':events}

    def get(self,card):
        with self.db() as c: return self._view(c,card)

    def command(self,card,version,rid,raw,source,lang,confirmation=None):
        if type(version) is not int or version<0 or not isinstance(rid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',rid):
            raise ValueError('Expected a nonnegative version and a valid request ID.')
        if not isinstance(raw,str) or not 1<=len(raw.strip())<=400 or source not in ('text','fixture','microphone') or lang not in ('en-IN','te-IN'):
            raise ValueError('Invalid command, input source or language.')
        if confirmation is not None and (not isinstance(confirmation,str) or not re.fullmatch(r'[a-f0-9]{32}',confirmation)):
            raise ValueError('Invalid confirmation reference.')
        canonical=dump([version,normalize(raw),source,lang,confirmation]); fingerprint=hashlib.sha256(canonical.encode()).hexdigest()
        with self.db(True) as c:
            r=self._row(c,card)
            receipt=c.execute('SELECT * FROM receipts WHERE card=? AND request_id=?',(card,rid)).fetchone()
            if receipt:
                if receipt['fingerprint'] not in (fingerprint,canonical): raise Conflict('This request ID was already used for a different command.')
                if receipt['fingerprint']==canonical: c.execute('UPDATE receipts SET fingerprint=? WHERE card=? AND request_id=?',(fingerprint,card,rid))
                return {'status':'replay','message':'Already processed. Showing the latest saved card.',
                        'card':self._view(c,card),'replayed':True}
            if r['version']!=version: raise Conflict('The card changed. Its latest state is loaded; review before trying again.')
            s=json.loads(r['state'])
            pending=json.loads(r['pending']) if r['pending'] else None
            next_pending=pending; new=s; recorded=None
            kind='error'; msg=''
            try:
                actions=parse(raw,s); op=actions[0]['kind']
                if op=='read':
                    kind,msg='read',say(s,lang)
                elif op=='filler':
                    kind,msg='ignored','Nothing changed. To save a reviewed change, say “confirm change” or tap Confirm and save.'
                elif op=='cancel':
                    next_pending=None; kind,msg='cancelled','Change cancelled. The saved card is unchanged.'
                elif op=='confirm':
                    if not pending or confirmation!=pending['id']:
                        raise RuleError('No matching change to confirm. Review the current card first.')
                    new=apply(s,pending['actions'])
                    recorded=('update',pending['summary'])
                    next_pending=None
                    kind,msg='committed',say(new,lang)
                elif op=='undo':
                    if source=='microphone':
                        raise RuleError('Use the Undo button to reverse a saved change.')
                    if s['finalized']: raise RuleError('A finalized card cannot be edited.')
                    row=c.execute("SELECT * FROM events WHERE card=? AND kind='update' AND undone=0 ORDER BY id DESC LIMIT 1",(card,)).fetchone()
                    if not row: raise RuleError('There is no change to undo.')
                    new=json.loads(row['before_state'])
                    c.execute('UPDATE events SET undone=1 WHERE id=?',(row['id'],))
                    next_pending=None
                    recorded=('undo','Undid: '+row['summary'])
                    kind,msg='committed',say(new,lang)
                else:
                    new=apply(s,actions)
                    summary='; '.join(describe(a,s) for a in actions)
                    risky=any(a['kind'] in {'remove','finish','inc','dec'} or
                              (a['kind']=='set' and a['item'] in s['items'] and (a['value']*2<s['items'][a['item']] or a['value']>2*s['items'][a['item']]))
                              for a in actions)
                    if new==s:
                        next_pending=None; kind,msg='read',say(s,lang)
                    elif source=='microphone' or risky:
                        next_pending={'id':uuid.uuid4().hex,'actions':actions,'summary':summary}
                        new=s; kind,msg='confirm','Review before saving: '+summary+'.'
                    else:
                        next_pending=None; recorded=('update',summary); kind,msg='committed',say(new,lang)
            except RuleError as e:
                new=s
                # A new unclear utterance must not leave an old proposal ready to confirm.
                if normalize(raw) not in {'confirm','confirm change','నిర్ధారించు'}: next_pending=None
                msg=str(e)
            if new!=s or next_pending!=pending:
                version+=1
                c.execute('UPDATE cards SET state=?,pending=?,version=? WHERE id=?',
                          (dump(new),dump(next_pending) if next_pending else None,version,card))
            if recorded:
                c.execute('INSERT INTO events (card,version,at,kind,summary,before_state,after_state) VALUES (?,?,?,?,?,?,?)',
                          (card,version,stamp(),*recorded,dump(s),dump(new)))
            reply={'status':kind,'message':msg}
            c.execute('INSERT INTO receipts VALUES (?,?,?,?)',(card,rid,fingerprint,dump(reply)))
            return {**reply,'card':self._view(c,card),'replayed':False}
