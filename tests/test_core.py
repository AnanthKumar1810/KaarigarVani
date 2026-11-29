import base64
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib import request,error
import uuid
import wave

from app import make_server
from engine import RuleError,amount,apply,parse,initial,totals
from store import Store,Conflict
from voice import Voice,VoiceError,local_english,number_words

class Core(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'data.sqlite3'
        self.store=Store(self.path);self.id=self.store.create('Bike 07')['id']

    def cmd(self,phrase,source='text',version=None,rid=None,token=True):
        c=self.store.get(self.id)
        return self.store.command(self.id,c['version'] if version is None else version,rid or uuid.uuid4().hex,phrase,source,'te-IN',c['pending']['id'] if token and c['pending'] else None)

    def setup_card(self):
        return self.cmd('add parts 150; add labour 300; paid 200')

    def test_happy_persistent_mixed_language(self):
        c=self.setup_card()['card']; self.assertEqual((c['total'],c['due']),(45000,25000))
        c=self.cmd('కూలి 250 కి మార్చు')['card']; self.assertEqual((c['total'],c['paid'],c['due']),(40000,20000,20000))
        self.assertEqual(c,Store(self.path).get(self.id)); self.assertIn('బాకీ 200',c['readback']['te-IN'])

    def test_mic_requires_review_confirm(self):
        self.setup_card()
        r=self.cmd('కూలి 250కి మార్చు','microphone');self.assertEqual(r['status'],'confirm')
        self.assertEqual(r['card']['total'],45000)
        self.assertEqual(self.cmd('confirm change',token=False)['status'],'error')
        filler=self.cmd('అవును','microphone');self.assertEqual(filler['status'],'ignored')
        self.assertEqual(filler['card']['total'],45000)
        r=self.cmd('నిర్ధారించు','microphone');self.assertEqual(r['status'],'committed')
        self.assertEqual(r['card']['total'],40000)
        self.assertEqual(len(r['card']['events']),2)

    def test_confirmation_cannot_confirm_unknown(self):
        self.setup_card(); self.cmd('remove labour')
        self.cmd('oops maybe remove something')
        self.assertEqual(self.cmd('confirm change')['status'],'error')
        self.assertEqual(self.store.get(self.id)['total'],45000)

    def test_ambiguous_same_alias_and_no_change(self):
        self.cmd('add brake cable 70; add clutch cable 125')
        r=self.cmd('change cable to 150'); self.assertIn('Which item?',r['message'])
        self.assertEqual(r['card']['total'],19500)
        fixed=self.cmd('బ్రేక్ కేబుల్ 100కి మార్చు')['card']
        self.assertEqual(fixed['total'],22500)

    def test_no_duplicate_and_repeat(self):
        self.setup_card()
        r=self.cmd('add parts 150');self.assertEqual(r['status'],'error');self.assertEqual(r['card']['total'],45000)
        r=self.cmd('change labour to 300');self.assertEqual(r['status'],'read')
        self.assertEqual(len(r['card']['events']),1)

    def test_add_then_set(self):
        r=self.cmd('add parts 150; change parts to 145')
        self.assertEqual(r['status'],'committed');self.assertEqual(r['card']['total'],14500)

    def test_overpayment_rollback(self):
        r=self.cmd('add labour 300; paid 301')
        self.assertEqual(r['status'],'error');self.assertEqual(r['card']['items'],[])

    def test_validation_no_partial_write(self):
        r=self.cmd('add labour 300; remove turbo')
        self.assertEqual(r['status'],'error');self.assertEqual(r['card']['total'],0)

    def test_undo_and_finalization(self):
        self.setup_card();self.cmd('change labour to 250');self.cmd('undo')
        c=self.store.get(self.id);self.assertEqual(c['total'],45000)
        self.assertEqual(c['events'][0]['kind'],'undo')
        self.assertEqual(self.cmd('finish')['status'],'confirm')
        self.assertTrue(self.cmd('confirm')['card']['finalized'])
        self.assertEqual(self.cmd('undo')['status'],'error')
        self.assertEqual(self.cmd('paid 25')['status'],'error')

    def test_replay_before_version_check(self):
        self.setup_card();v=self.store.get(self.id)['version']; rid='same-identifier-432'
        first=self.cmd('paid 50',version=v,rid=rid); second=self.cmd('paid 50',version=v,rid=rid)
        self.assertEqual(first['card']['paid'],25000);self.assertTrue(second['replayed'])
        self.assertEqual(second['card']['paid'],25000)
        self.cmd('paid 15')
        replay=self.cmd('paid 50',version=v,rid=rid)
        self.assertEqual((replay['status'],replay['card']['paid']),('replay',26500))
        self.assertNotIn('rupees',replay['message'])
        with self.assertRaises(Conflict): self.cmd('paid 60',version=v,rid=rid)
        with self.assertRaises(Conflict): self.cmd('paid 60',version=v)

    def test_concurrent_updates_same_version_only_one_write(self):
        self.setup_card();v=self.store.get(self.id)['version']
        def call(i):
            try: return self.cmd(f'paid {i}',version=v)['status']
            except Conflict: return 'conflict'
        with ThreadPoolExecutor(2) as pool:
            result=list(pool.map(call,[10,20]))
        self.assertCountEqual(result,['committed','conflict'])
        self.assertIn(self.store.get(self.id)['paid'],[21000,22000])

    def test_cancel_retains_committed_state(self):
        self.setup_card();self.cmd('remove labour')
        r=self.cmd('cancel');self.assertIsNone(r['card']['pending']);self.assertEqual(r['card']['due'],25000)

    def test_large_change_and_delta_confirmation(self):
        self.setup_card()
        self.assertEqual(self.cmd('change labour to 1000')['status'],'confirm');self.cmd('cancel')
        self.assertEqual(self.cmd('increase labour by 10')['status'],'confirm')
        self.assertEqual(self.cmd('confirm')['card']['total'],46000)

    def test_audit_replay_consistent(self):
        self.setup_card()
        for price in range(230,260):
            c=self.cmd(f'change labour to {price}')['card']
            self.assertEqual(c['due'],c['total']-c['paid'])
        self.cmd('undo');self.cmd('undo')
        with self.store.db() as db:
            s=initial()
            for e in db.execute('SELECT * FROM events ORDER BY id'):
                self.assertEqual(s,json.loads(e['before_state']))
                s=json.loads(e['after_state'])
            self.assertEqual(totals(s)['due'],self.store.get(self.id)['due'])

    def test_valid_money(self):
        for token,n in [('₹250.25',25025),('.50',50),('౨౫౦',25000),('two hundred and fifty',25000),
                        ('రెండు వందల యాభై',25000),('98,000',9800000),('1,00,000',10000000),
                        ('fifty-five',5500),('two thousand five hundred',250000),('1.01',101)]:
            with self.subTest(token): self.assertEqual(amount(token),n)

    def test_money_rejections(self):
        for token in ['1,00','-fifty','2₹50','minus six','-5','1e4','zero','one and fifty','1.345','150 or 250','100001','fifteen fifty','125 later','20 30','two and','one hundred and']:
            with self.subTest(token),self.assertRaises(RuleError): amount(token)

    def test_offline_audio_exact_slots(self):
        self.setup_card();card=self.store.get(self.id)
        self.assertEqual(number_words(100025),['one','lakh','twenty','five'])
        with wave.open(BytesIO(local_english(card)),'rb') as wav:
            self.assertEqual(wav.getframerate(),16000)
            self.assertGreater(wav.getnframes(),16000*3)

class HTTP(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.mock=Voice();self.mock.key=''
        self.server=make_server('127.0.0.1',0,Path(self.tmp.name)/'e2e.sqlite3',self.mock)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.url='http://127.0.0.1:'+str(self.server.server_port)

    def req(self,path,body=None,headers=None,binary=False):
        h=headers or {}
        if isinstance(body,dict): h={**h,'Content-Type':'application/json'};body=json.dumps(body).encode()
        try:
            with request.urlopen(request.Request(self.url+path,data=body,headers=h),timeout=4) as r:
                return r.status,r.read() if binary else json.load(r)
        except error.HTTPError as e:
            return e.code,json.load(e)

    def test_browser_static_http_and_readback(self):
        code,body=self.req('/',binary=True);self.assertEqual(code,200);self.assertIn(b'Workshop desk',body)
        self.assertEqual(self.req('/api/health')[1]['voice_provider'],'not_configured')
        _,c=self.req('/api/cards',{'label':'Test card'})
        path='/api/cards/'+c['id']
        code,v=self.req(path+'/command',{'text':'add parts 150','request_id':uuid.uuid4().hex,'version':0})
        self.assertEqual((code,v['card']['total']),(200,15000))
        code,aud=self.req(path+'/readback',{'language':'en-IN'},binary=True)
        self.assertEqual(code,200);self.assertEqual(aud[:4],b'RIFF')
        self.assertEqual(self.req(path+'/readback',{'language':'en-IN','version':0})[0],409)

    def test_readback_rejects_result_if_card_changes_during_synthesis(self):
        _,c=self.req('/api/cards',{'label':'Busy card'})
        path='/api/cards/'+c['id']
        self.mock.key='simulation-only'
        def slow_readback(text,lang):
            self.server.store.command(c['id'],0,uuid.uuid4().hex,'add parts 150','text','en-IN')
            return local_english({'total':0,'paid':0,'due':0})
        with patch.object(self.mock,'tts',side_effect=slow_readback):
            code,_=self.req(path+'/readback',{'language':'en-IN','version':0})
        self.assertEqual(code,409)
        self.assertEqual(self.req(path)[1]['total'],15000)

    def test_block_cross_origin_and_bad_upload(self):
        self.assertEqual(self.req('/api/cards',{'label':'Bad'},{'Origin':'https://invalid.example'})[0],403)
        self.assertEqual(self.req('/api/cards',{'label':'Bad'},{'Host':'example.invalid'})[0],403)
        self.assertEqual(self.req('/api/transcribe',b'xx',{'Content-Type':'text/plain'})[0],400)
        self.assertEqual(self.req('/api/transcribe',b'xx',{'Content-Type':'audio/wav'})[0],502)
        self.assertEqual(self.req('/api/cards')[1]['cards'],[])

class Provider(unittest.TestCase):
    def test_adapter_wires_audio_transcript_and_tts(self):
        v=Voice();v.key='test-not-a-real-key'
        wav=local_english({'total':40000,'paid':20000,'due':20000})
        with patch.object(v,'_post',side_effect=[{'transcript':'కూలి 250 కి మార్చు'}, {'audios':[base64.b64encode(wav).decode()]}]) as post:
            self.assertEqual(v.stt(b'webm-audio','audio/webm'),'కూలి 250 కి మార్చు')
            self.assertEqual(v.tts('బాకీ 200 రూపాయలు.','te-IN'),wav)
        stt,tts=[x.args for x in post.call_args_list]
        self.assertIn(b'name="file"; filename="command.webm"',stt[1]); self.assertIn(b'saaras:v4',stt[1]); self.assertIn(b'Brake cable',stt[1])
        self.assertEqual(json.loads(tts[1])['language_code'],'te-IN')

    def test_malformed_provider_outputs_fail_closed(self):
        v=Voice()
        with patch.object(v,'_post',return_value={'audios':['invalid']}),self.assertRaises(VoiceError):
            v.tts('test','en-IN')
        with patch.object(v,'_post',return_value={'transcript':'  '}),self.assertRaises(VoiceError):
            v.stt(b'x','audio/wav')

if __name__=='__main__': unittest.main()
