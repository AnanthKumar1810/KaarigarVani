"""Opt-in, non-mutating paired REST/realtime Sarvam test over consented local WAVs.

Manifest JSON: [{ "wav":"sample.wav", "ref":"change labour to 250" }, ...].
Explicit --send-consented-audio required; no transcript stored in report.
"""
from argparse import ArgumentParser
import asyncio
import base64
import json
from pathlib import Path
from time import perf_counter
from urllib.parse import urlencode
import wave
from contextlib import suppress

from audio_processing import AudioProcessing, pcm16
from engine import CATALOG, RuleError, parse
from voice import Voice

SYNTHETIC_STATE={'items':{item:30000 for item in CATALOG},'paid':0,'finalized':False}
SAFE_FIELDS=('kind','item','value')
URL='wss://api.sarvam.ai/speech-to-text-realtime/ws'

def meaning(phrase):
    try: return [tuple(row.get(k) for k in SAFE_FIELDS) for row in parse(phrase,SYNTHETIC_STATE)]
    except RuleError: return None

async def send_turn(ws,pcm,*,pace=True,final_timeout=12):
    if not 3200<=len(pcm)<=640000 or len(pcm)%2: raise ValueError('Expected 0.1 to 20 seconds of 16 kHz mono PCM16.')
    ready=perf_counter()
    def event(kind,**data): return json.dumps({'event':kind,**data})
    await ws.send(event('speech_start'))
    for i in range(0,len(pcm),3200):
        chunk=pcm[i:i+3200]
        await ws.send(event('audio_input',audio=base64.b64encode(chunk).decode()))
        if pace: await asyncio.sleep(len(chunk)/32000)
    stop=perf_counter()
    await ws.send(event('speech_end'))
    async def read_final():
        while True:
            event=json.loads(await ws.recv())
            if event.get('event')=='error' and event.get('is_fatal'): raise RuntimeError('Sarvam ended the turn with a provider error.')
            if event.get('event')=='transcript.final':
                phrase=event.get('text','')
                if not isinstance(phrase,str) or not phrase.strip(): raise RuntimeError('No usable final transcript.')
                return phrase
            if event.get('event')=='session.end': raise RuntimeError('Session ended without a final transcript.')
    final=await asyncio.wait_for(read_final(),final_timeout)
    with suppress(Exception): await ws.send(event('end'))
    return final,round((perf_counter()-stop)*1000),round((stop-ready)*1000)

async def realtime(voice,pcm):
    from websockets.asyncio.client import connect
    terms=list(dict.fromkeys(word for item in CATALOG.values() for word in item[:2]))
    params={'language_code':'auto','model':'saaras:v4','endpointing':'manual','encoding':'linear16',
            'sample_rate':'16000','mode':voice.mode,'stream_type':'balanced'}
    if voice.keyterms: params['keyterms']=json.dumps(terms,ensure_ascii=False)
    before=perf_counter()
    async with connect(URL+'?'+urlencode(params),additional_headers={'api-subscription-key':voice.key},
                       open_timeout=10,close_timeout=2,max_size=65536) as ws:
        setup=round((perf_counter()-before)*1000)
        text,final,send=await send_turn(ws,pcm)
        return text,{'connect_ms':setup,'stop_to_final_ms':final,'stream_audio_ms':send}

def main():
    p=ArgumentParser();p.add_argument('manifest',type=Path)
    p.add_argument('--send-consented-audio',action='store_true');p.add_argument('--realtime',action='store_true')
    p.add_argument('--profiles',choices=('raw','bandpass','denoise'),nargs='+',default=['raw'])
    p.add_argument('--ab-keyterms',action='store_true');a=p.parse_args()
    v=Voice()
    if not a.send_consented_audio or not v.key: p.error('Provide server-side key and explicitly consent to sending fixture audio to Sarvam.')
    rows=json.loads(a.manifest.read_text(encoding='utf-8'))
    for i,row in enumerate(rows,1):
        path=(a.manifest.parent/row['wav']).resolve()
        if path.stat().st_size>3_000_000: raise ValueError('Use short clips only.')
        raw=path.read_bytes()
        with wave.open(str(path)) as w:
            if not .1<=w.getnframes()/w.getframerate()<=20: raise ValueError('Use a WAV between .1 and 20 seconds.')
        expected=meaning(row['ref'])
        if expected is None: raise ValueError(f'Row {i}: reference is not a supported command.')
        for profile in a.profiles:
            for kt in ([False,True] if a.ab_keyterms else [v.keyterms]):
                v.keyterms=kt
                clip, media, diagnostics=AudioProcessing(profile).run(raw,'audio/wav')
                start=perf_counter()
                text=v.stt(clip,media)
                parsed=meaning(text)
                print(json.dumps({'fixture':i,'mode':'REST','keyterms':kt,'exact_action':parsed==expected,
                                  'recognized_action':parsed is not None,'stop_to_final_ms':round((perf_counter()-start)*1000),
                                  **diagnostics},ensure_ascii=False),flush=True)
        if a.realtime:
            text,timing=asyncio.run(realtime(v,pcm16(raw,'audio/wav')))
            parsed=meaning(text)
            print(json.dumps({'fixture':i,'mode':'Realtime replay','exact_action':parsed==expected,
                              'recognized_action':parsed is not None,**timing}),flush=True)
if __name__=='__main__': main()
