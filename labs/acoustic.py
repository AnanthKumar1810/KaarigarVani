"""Keyless synthetic signal smoke test. This is not a recognition benchmark."""
import argparse
from pathlib import Path
from time import perf_counter
import json
import random
import struct
import subprocess
import math

from audio_processing import AudioProcessing, Silero, as_wav, pcm16

def samples(text):
    r=subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',f'flite=text={text}:voice=slt','-ac','1','-ar','16000','-f','s16le','pipe:1'],
                     capture_output=True,check=True,timeout=5)
    return [v[0] for v in struct.iter_unpack('<h',r.stdout)]

def db(xs):
    return round(10*math.log10(max(1,sum(x*x for x in xs)/len(xs))/32768**2),1)

def main():
    p=argparse.ArgumentParser();p.add_argument('--silero');a=p.parse_args()
    m=Silero(a.silero) if a.silero else None
    speech=samples('change labour to two hundred and fifty')
    prefix=8000; suffix=11200; rnd=random.Random(20261129)
    signal=[0]*prefix+speech+[0]*suffix
    speech_rms=math.sqrt(sum(v*v for v in speech)/len(speech))
    for snr in (None,20,10,0,'noise-only','impulse'):
        noise_level=0 if snr is None else speech_rms/(10**(snr/20)) if isinstance(snr,int) else speech_rms*.5
        subject=[0]*len(signal) if isinstance(snr,str) else signal
        values=[round(min(32767,max(-32768,x+rnd.uniform(-1,1)*noise_level*math.sqrt(3)))) for x in subject]
        if snr=='impulse': values[9000:9100]=[22000,-22000]*50
        w=as_wav(struct.pack('<'+'h'*len(values),*values))
        for profile in ('raw','bandpass','denoise'):
            t=perf_counter(); data=pcm16(w,'audio/wav',profile)
            ms=round((perf_counter()-t)*1000,1)
            x=[v[0] for v in struct.iter_unpack('<h',data)]
            row={'synthetic_case':snr if snr is not None else 'clean','profile':profile,
                 'length_ms':round(len(x)/16),'filter_ms':ms,'leading_rms_dbfs':db(x[:prefix//2])}
            if m:
                stats=m.inspect(data);row.update(stats)
            print(json.dumps(row))
if __name__=='__main__': main()
