"""Local-first prototype HTTP interface (Python 3.10+, no dependencies)."""
import argparse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
from time import perf_counter
from urllib.parse import urlsplit

from store import Store, Conflict
from audio_processing import AudioProcessing, DEMUX
from voice import Voice, VoiceError, local_english

WEB=Path(__file__).parent/'web'
ASSETS={'/':('index.html','text/html'),'/app.js':('app.js','text/javascript'),'/turn.mjs':('turn.mjs','text/javascript'),'/style.css':('style.css','text/css')}
CARD=re.compile(r'/api/cards/([a-f0-9]{32})(/command|/readback)?\Z')

class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'

    def send(self,status,data,media='application/json'):
        is_json=media=='application/json'
        if is_json: data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',media+('; charset=utf-8' if is_json or media.startswith('text/') else ''))
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.send_header('Permissions-Policy','microphone=(self)')
        if self.command=='POST': self.send_header('Connection','close'); self.close_connection=True
        self.end_headers()
        self.wfile.write(data)

    def check_host(self):
        raw=self.headers.get('Host','').lower()
        if not re.fullmatch(r'(localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?',raw):
            raise PermissionError('Only local browser access is enabled.')
        if self.command=='POST':
            origin=self.headers.get('Origin')
            if origin and origin not in ('http://'+raw,'https://'+raw):
                raise PermissionError('Cross-origin requests are blocked.')
            if self.headers.get('Sec-Fetch-Site') in ('cross-site','same-site'):
                raise PermissionError('Cross-origin requests are blocked.')

    def read_body(self,limit):
        raw=self.headers.get('Content-Length','')
        if not raw.isascii() or not raw.isdigit() or len(raw)>9 or not 0<int(raw)<=limit:
            raise ValueError('Request body is missing or too large.')
        body=self.rfile.read(int(raw))
        if len(body)!=int(raw): raise ValueError('Incomplete request body.')
        return body

    def read_json(self):
        if self.headers.get_content_type()!='application/json': raise ValueError('Send JSON.')
        data=json.loads(self.read_body(8192))
        if not isinstance(data,dict): raise ValueError('Expected a JSON object.')
        return data

    def route(self):
        self.check_host()
        path=urlsplit(self.path).path
        c=self.server.store; v=self.server.voice
        match=CARD.fullmatch(path)
        if self.command=='GET':
            if path in ASSETS:
                file,mime=ASSETS[path]
                return self.send(200,(WEB/file).read_bytes(),mime)
            if path=='/api/health':
                with c.db() as db: db.execute('SELECT version FROM cards LIMIT 1').fetchone()
                return self.send(200,{'status':'ok','voice_provider':'sarvam' if v.key else 'not_configured'})
            if path=='/api/cards': return self.send(200,{'cards':c.list()})
            if match and not match[2]: return self.send(200,c.get(match[1]))
        else:
            if path=='/api/cards':
                return self.send(201,c.create(self.read_json().get('label')))
            if path=='/api/transcribe':
                media=self.headers.get_content_type()
                if media not in DEMUX: raise ValueError('Unsupported audio format.')
                raw=self.read_body(3_000_000)
                audio,kind,diagnostics=self.server.audio.run(raw,media)
                stt_start=perf_counter()
                transcript=v.stt(audio,kind)
                return self.send(200,{'text':transcript,'provider':'sarvam','ms':round((perf_counter()-stt_start)*1000),**diagnostics})
            if match and match[2]=='/command':
                b=self.read_json()
                started=perf_counter()
                result=c.command(match[1],b.get('version'),b.get('request_id'),b.get('text'),
                            b.get('source','text'),b.get('language','en-IN'),b.get('confirmation'))
                return self.send(200,{**result,'command_ms':round((perf_counter()-started)*1000,1)})
            if match and match[2]=='/readback':
                body=self.read_json(); lang=body.get('language','en-IN')
                if lang not in ('en-IN','te-IN'): raise ValueError('Unsupported readback language.')
                card=c.get(match[1]); kind=body.get('kind','balance')
                if kind not in ('balance','proposal'): raise ValueError('Unsupported readback type.')
                version=body.get('version')
                if version is not None and version!=card['version']:
                    raise Conflict('Card changed before readback. Load the latest card and listen again.')
                if kind=='proposal':
                    if not card['pending']: raise Conflict('This card has no current proposal.')
                    spoken=v.tts(card['pending']['speech'][lang],lang)
                elif not v.key and lang=='en-IN':
                    spoken=local_english(card)
                else:
                    spoken=v.tts(card['readback'][lang],lang)
                if c.get(card['id'])['version']!=card['version']:
                    raise Conflict('Card changed while generating readback. Listen again.')
                return self.send(200,spoken,'audio/wav')
        return self.send(404,{'error':'Page or endpoint not found.'})

    def handle_request(self):
        self.connection.settimeout(30)
        try: self.route()
        except PermissionError as e: self.send(403,{'error':str(e)})
        except Conflict as e: self.send(409,{'error':str(e)})
        except KeyError: self.send(404,{'error':'Job card not found.'})
        except VoiceError as e: self.send(502,{'error':str(e)})
        except (ValueError,TypeError,UnicodeError): self.send(400,{'error':'Invalid input. Check the command, audio size, or job label and try again.'})
        except (BrokenPipeError, ConnectionResetError, TimeoutError): self.close_connection=True
        except Exception:
            self.log_error('Internal request error',)
            self.send(500,{'error':'The service could not finish the request. Reload the card before retrying.'})
    do_GET=do_POST=handle_request

def make_server(host,port,db,voice=None):
    server=ThreadingHTTPServer((host,port),Handler)
    server.store=Store(db)
    server.voice=voice if voice is not None else Voice()
    server.audio=AudioProcessing(os.environ.get('KV_AUDIO_PROFILE','raw'),os.environ.get('KV_SILERO_MODEL',''))
    return server

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--host',default=os.environ.get('KV_HOST','127.0.0.1'))
    p.add_argument('--port',default=int(os.environ.get('KV_PORT','8765')),type=int)
    p.add_argument('--db',default=os.environ.get('KV_DB','data/kaarigar.sqlite3'))
    a=p.parse_args()
    with make_server(a.host,a.port,a.db) as server:
        print(f'KaarigarVani: http://localhost:{server.server_port}',flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
