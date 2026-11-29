"""Optional bounded preprocessing and Silero diagnostics. Core works without these."""
import io
from pathlib import Path
import shutil
import subprocess
from time import perf_counter
import wave

DEMUX={'audio/webm':'matroska','audio/wav':'wav','audio/ogg':'ogg','audio/mp4':'mov'}
PROFILES={'raw':None, 'bandpass':'highpass=f=90,lowpass=f=7300',
          'denoise':'highpass=f=90,lowpass=f=7300,afftdn=nr=8:nf=-48:tn=1'}

def pcm16(audio,media,profile='raw'):
    """Decode only expected media, no network/files as inputs, at most 25 seconds."""
    decoder=shutil.which('ffmpeg')
    if not decoder or media not in DEMUX or profile not in PROFILES or not audio or len(audio)>3_000_000:
        raise ValueError('Expected a supported clip and FFmpeg on PATH.')
    filters=['-af',PROFILES[profile]] if PROFILES[profile] else []
    result=subprocess.run([decoder,'-nostdin','-hide_banner','-loglevel','error',
                '-protocol_whitelist','pipe','-threads','1','-f',DEMUX[media],'-i','pipe:0',
                '-map','0:a:0','-vn','-sn','-dn','-t','25',*filters,'-f','s16le','-ac','1','-ar','16000','pipe:1'],
                input=audio,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5)
    if result.returncode or len(result.stdout)<640 or len(result.stdout)>800_000:
        raise ValueError('Recording could not be decoded.')
    return result.stdout

def as_wav(pcm):
    output=io.BytesIO()
    with wave.open(output,'wb') as w:
        w.setparams((1,2,16000,0,'NONE','not compressed'));w.writeframes(pcm)
    return output.getvalue()

class Silero:
    """Silero v6 ONNX; only derived frame statistics, never a write or hard gate."""
    def __init__(self,model):
        import numpy as np
        import onnxruntime as ort
        self.np=np
        options=ort.SessionOptions()
        options.intra_op_num_threads=options.inter_op_num_threads=1
        self.model=ort.InferenceSession(str(Path(model)),sess_options=options,providers=['CPUExecutionProvider'])
        required={'input','state','sr'}
        if {i.name for i in self.model.get_inputs()}!=required: raise ValueError('Expected a supported Silero ONNX model.')

    def scores(self,pcm):
        np=self.np
        x=np.frombuffer(pcm,dtype='<i2').astype(np.float32)/32768
        state=np.zeros((2,1,128),dtype=np.float32)
        context=np.zeros(64,dtype=np.float32)
        sr=np.array(16000,dtype=np.int64)
        for start in range(0,len(x),512):
            step=x[start:start+512]
            if len(step)<512: step=np.pad(step,(0,512-len(step)))
            p,state=self.model.run(None,{'input':np.concatenate((context,step))[None,:],'state':state,'sr':sr})
            context=step[-64:]
            yield float(p[0][0])

    def inspect(self,pcm):
        started=perf_counter()
        values=list(self.scores(pcm))
        return {'speech_frames':sum(v>=.55 for v in values),'total_frames':len(values),
                'vad_ms':round((perf_counter()-started)*1000,1)}

class AudioProcessing:
    def __init__(self,profile='raw',silero_model=''):
        if profile not in PROFILES: raise ValueError('KV_AUDIO_PROFILE must be raw, bandpass or denoise.')
        self.profile=profile
        self.silero=Silero(silero_model) if silero_model else None

    def run(self,audio,media):
        if self.profile=='raw' and not self.silero: return audio,media,{'audio_profile':'raw'}
        started=perf_counter()
        pcm=None
        try:
            pcm=pcm16(audio,media,self.profile)
        except (ValueError,subprocess.TimeoutExpired,OSError):
            return audio,media,{'audio_profile':'raw fallback','preprocess_ms':round((perf_counter()-started)*1000,1)}
        result={'audio_profile':self.profile,'preprocess_ms':round((perf_counter()-started)*1000,1)}
        if self.silero:
            try: result.update(self.silero.inspect(pcm))
            except Exception: result['vad_error']=True
        if self.profile=='raw': return audio,media,result
        return as_wav(pcm),'audio/wav',result
