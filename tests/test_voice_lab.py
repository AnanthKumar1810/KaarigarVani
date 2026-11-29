import asyncio
import json
import shutil
import unittest
from unittest.mock import patch

from audio_processing import AudioProcessing, as_wav, pcm16
from labs.compare_stt import send_turn
from voice import local_english

class FakeSocket:
    def __init__(self,messages):
        self.events=iter(messages)
        self.sent=[]
    async def send(self,w): self.sent.append(json.loads(w))
    async def recv(self): return json.dumps(next(self.events))

class RealtimeLab(unittest.IsolatedAsyncioTestCase):
    async def test_partials_never_escape_transcription_boundary(self):
        socket=FakeSocket([{'event':'session.begin'},{'event':'transcript.partial','text':'change labour to 25'},
                            {'event':'transcript.final','text':'change labour to 250'}])
        result=await send_turn(socket,bytes(6400),pace=False)
        self.assertEqual(result[0],'change labour to 250')
        self.assertEqual([a['event'] for a in socket.sent],['speech_start','audio_input','audio_input','speech_end','end'])
    async def test_fatal_never_returns_partial(self):
        socket=FakeSocket([{'event':'transcript.partial','text':'paid 200'},{'event':'error','is_fatal':True}])
        with self.assertRaisesRegex(RuntimeError,'provider error'): await send_turn(socket,bytes(6400),pace=False)

class Preprocessing(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ffmpeg'),'ffmpeg not installed')
    def test_bandpass_and_denoise_are_bounded_pcm16(self):
        raw=local_english({'total':40000,'paid':20000,'due':20000})
        expected=pcm16(raw,'audio/wav')
        for mode in ['bandpass','denoise']:
            with self.subTest(mode=mode):
                s,kind,diag=AudioProcessing(mode).run(raw,'audio/wav')
                self.assertEqual(kind,'audio/wav')
                self.assertEqual(diag['audio_profile'],mode)
                self.assertEqual(len(pcm16(s,kind)),len(expected))
    def test_bad_codec_uses_explicit_raw_fallback(self):
        with patch('audio_processing.pcm16',side_effect=ValueError()):
            payload, media, diag=AudioProcessing('denoise').run(b'x','audio/webm')
        self.assertEqual((payload,media,diag['audio_profile']),(b'x','audio/webm','raw fallback'))

if __name__=='__main__': unittest.main()
