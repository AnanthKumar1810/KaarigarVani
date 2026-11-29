import base64
import binascii
from pathlib import Path

import httpx

ROOT = "https://api.sarvam.ai"
AUDIO_TYPES = {
    ".webm": "audio/webm", ".mp4": "audio/mp4", ".m4a": "audio/mp4",
    ".ogg": "audio/ogg", ".wav": "audio/wav", ".mp3": "audio/mpeg",
}
MAX_AUDIO = 4 * 1024 * 1024

class SpeechUnavailable(Exception):
    pass

class Sarvam:
    def __init__(self, key):
        self.key = key

    def headers(self):
        if not self.key:
            raise SpeechUnavailable("Sarvam is not configured. Use sample or typed commands.")
        return {"api-subscription-key": self.key}

    async def post(self, endpoint, **kwargs):
        headers = self.headers()
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.post(ROOT + endpoint, headers=headers, **kwargs)
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("Invalid speech response")
                return payload
        except (httpx.HTTPError, ValueError):
            raise SpeechUnavailable("Speech service is unavailable. Use typed commands and on-screen readback.") from None

    async def transcribe(self, filename, audio, language):
        suffix = Path(filename).suffix.lower()
        mime = AUDIO_TYPES[suffix]
        payload = await self.post("/speech-to-text",
                                  files={"file": (f"command{suffix}", audio, mime)},
                                  data={"model": "saaras:v4", "mode": "codemix", "language_code": language})
        transcript = payload.get("transcript")
        if not isinstance(transcript, str) or not transcript.strip() or len(transcript) > 240:
            raise SpeechUnavailable("No usable transcript. Repeat one short command or type it.")
        return transcript.strip()

    async def synthesize(self, message, language):
        payload = await self.post("/text-to-speech", json={
            "text": message, "language_code": language, "model": "bulbul:v3",
            "speaker": "shubh", "output_audio_codec": "wav",
        })
        try:
            audio = base64.b64decode(payload["audios"][0], validate=True)
            if not audio:
                raise ValueError
            return audio
        except (TypeError, KeyError, IndexError, ValueError, binascii.Error):
            raise SpeechUnavailable("No audio readback was returned. Read the on-screen response.") from None

