"""Server-only Sarvam adapter. No secrets, audio or provider errors stored."""
import base64
import json
from io import BytesIO
from pathlib import Path
import wave
import os
import uuid
from urllib import request, error
from engine import CATALOG

class VoiceError(Exception):
    pass

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

class Voice:
    def __init__(self):
        self.key=os.environ.get('SARVAM_API_KEY','').strip()
        self.speaker=os.environ.get('SARVAM_SPEAKER','simran_en_customer')
        self.mode=os.environ.get('SARVAM_STT_MODE','codemix')
        self.keyterms=os.environ.get('KV_STT_KEYTERMS','1')!='0'
        if self.mode not in {'codemix','transcribe'}: raise ValueError('Use codemix or transcribe for STT.')

    def _post(self,path,data,ctype):
        if not self.key: raise VoiceError('Sarvam is not configured. Use transcript mode or set SARVAM_API_KEY on the server.')
        req=request.Request('https://api.sarvam.ai'+path, data=data,
                            headers={'api-subscription-key':self.key,'Content-Type':ctype,'Accept':'application/json'})
        try:
            with request.build_opener(NoRedirect()).open(req,timeout=20) as res:
                payload=json.loads(res.read(8_000_000))
            if not isinstance(payload,dict): raise ValueError('Unexpected provider response')
            return payload
        except error.HTTPError as e:
            code=e.code; e.close()
            if code in (401,403): raise VoiceError('Sarvam rejected the server API key.') from None
            if code==429: raise VoiceError('Sarvam is rate-limited. Wait or use transcript mode.') from None
            raise VoiceError(f'Sarvam could not process this request (HTTP {code}). Try another recording or use transcript mode.') from None
        except (OSError,ValueError):
            raise VoiceError('Could not reach Sarvam or read its response. Try again or use transcript mode.') from None

    def stt(self, audio, media):
        types={'audio/webm':'webm','audio/wav':'wav','audio/ogg':'ogg','audio/mp4':'mp4'}
        if media not in types or not audio: raise ValueError('Unsupported or empty recording.')
        boundary='KaarigarVani'+uuid.uuid4().hex
        body=[]
        keyterms=list(dict.fromkeys(word for item in CATALOG.values() for word in item[:2]))
        fields={'model':'saaras:v4','mode':self.mode,'language_code':'unknown'}
        if self.keyterms: fields['keyterms']=json.dumps(keyterms,ensure_ascii=False)
        for field,value in fields.items():
            body.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n{value}\r\n'.encode())
        body.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="command.{types[media]}"\r\nContent-Type: {media}\r\n\r\n'.encode(),audio,f'\r\n--{boundary}--\r\n'.encode()])
        payload=self._post('/speech-to-text',b''.join(body),'multipart/form-data; boundary='+boundary)
        transcript=payload.get('transcript')
        if not isinstance(transcript,str) or not 1<=len(transcript.strip())<=400:
            raise VoiceError('No usable command was transcribed. Speak a short command or type it.')
        return transcript.strip()

    def tts(self,text,lang):
        payload=self._post('/text-to-speech',json.dumps({'text':text,'language_code':lang,
                          'model':'bulbul:v4-flash','speaker':self.speaker,'output_audio_codec':'wav','enable_preprocessing':True},
                          ensure_ascii=False).encode(),'application/json')
        try:
            decoded=base64.b64decode(payload['audios'][0],validate=True)
            if not decoded.startswith(b'RIFF') or decoded[8:12]!=b'WAVE': raise ValueError()
            return decoded
        except (IndexError,KeyError,ValueError,TypeError):
            raise VoiceError('Sarvam did not return usable WAV audio.') from None

# These word clips were generated from English text with Flite. This path
# reads verified values from SQLite and makes no network requests.
SMALL = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split()
DECADES = 'zero ten twenty thirty forty fifty sixty seventy eighty ninety'.split()
CLIPS = Path(__file__).parent/'audio'

def number_words(n):
    if n<20: return [SMALL[n]]
    if n<100: return [DECADES[n//10]]+([SMALL[n%10]] if n%10 else [])
    for unit,word in [(100_000,'lakh'),(1000,'thousand'),(100,'hundred')]:
        if n>=unit:
            a,b=divmod(n,unit)
            return number_words(a)+[word]+(number_words(b) if b else [])

def value_words(paise):
    whole, sub=divmod(paise,100)
    return number_words(whole)+['rupee' if whole==1 else 'rupees']+(number_words(sub)+['paisa' if sub==1 else 'paise'] if sub else [])

def local_english(card):
    result=BytesIO()
    with wave.open(result,'wb') as dst:
        dst.setparams((1,2,16000,0,'NONE','not compressed'))
        for field,label in [('total','total'),('paid','paid'),('due','balance_due')]:
            for word in [label]+value_words(card[field]):
                with wave.open(str(CLIPS/(word+'.wav')),'rb') as src:
                    dst.writeframesraw(src.readframes(src.getnframes()))
                dst.writeframesraw(b'\0'*640)
            dst.writeframesraw(b'\0'*5600)
    return result.getvalue()
