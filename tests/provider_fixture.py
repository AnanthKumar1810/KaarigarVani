"""Testing-only stand-in for the upstream Sarvam API. Not a speech recognizer."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import make_server
from voice import local_english

class Fixture:
    key='testing-not-a-real-key'
    def stt(self,audio,media):
        if len(audio)<100 or media!='audio/webm' or not audio.startswith(bytes.fromhex('1a45dfa3')):
            raise ValueError('Expected Chromium-recorded WebM.')
        return 'కూలి 250 కి మార్చు'
    def tts(self,text,language):
        if '250' in text: return local_english({'total':25000,'paid':0,'due':25000})
        if '400' not in text or '200' not in text: raise ValueError('Expected saved total and balance in readback.')
        return local_english({'total':40000,'paid':20000,'due':20000})

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--port',type=int,required=True);p.add_argument('--db',required=True)
    a=p.parse_args()
    make_server('127.0.0.1',a.port,a.db,Fixture()).serve_forever()
