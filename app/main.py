import os
from pathlib import Path
from typing import Literal
from uuid import UUID

from dotenv import load_dotenv
from fastapi import FastAPI, Form, HTTPException, UploadFile
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .ledger import Conflict, Ledger
from .speech import AUDIO_TYPES, MAX_AUDIO, Sarvam, SpeechUnavailable

Language = Literal["en-IN", "te-IN"]

class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    command_id: UUID
    expected_revision: int = Field(ge=0, strict=True)
    transcript: str = Field(min_length=1, max_length=240)
    language: Language = "en-IN"
    confirmation_token: str | None = Field(default=None, max_length=36)

class SpeechRequest(BaseModel):
    message: str = Field(min_length=1, max_length=700)
    language: Language = "en-IN"

def create_app(db=None, speech=None, serve_frontend=True):
    load_dotenv()
    ledger = Ledger(db or os.getenv("KAARIGAR_DB", "data/kaarigar.sqlite3"))
    voice = speech if speech is not None else Sarvam(os.getenv("SARVAM_API_KEY", "").strip())
    api = FastAPI(title="KaarigarVani", version="1.0.0")

    @api.get("/api/health")
    def health():
        return {"status": "ok", "voice": "sarvam" if voice.key else "keyless"}

    @api.get("/api/cards")
    def cards():
        return ledger.list_cards()

    @api.get("/api/cards/{card_id}")
    def card(card_id: UUID):
        return ledger.get(str(card_id))

    @api.get("/api/cards/{card_id}/events")
    def events(card_id: UUID):
        return ledger.events(str(card_id))

    @api.post("/api/cards/{card_id}/commands")
    def command(card_id: UUID, body: Command):
        try:
            return ledger.execute(str(card_id), body)
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from None

    @api.post("/api/speech/transcribe")
    async def transcribe(file: UploadFile, language: Language = Form("en-IN")):
        filename = file.filename or ""
        if Path(filename).suffix.lower() not in AUDIO_TYPES:
            raise HTTPException(415, "Choose a supported audio recording.")
        audio = await file.read(MAX_AUDIO + 1)
        if not audio or len(audio) > MAX_AUDIO:
            raise HTTPException(400, "Record one short command (maximum upload is 4 MB).")
        try:
            transcript = await voice.transcribe(filename, audio, language)
        except SpeechUnavailable as exc:
            raise HTTPException(503, str(exc)) from None
        return {"transcript": transcript, "source": "sarvam"}

    @api.post("/api/speech/speak", response_class=Response)
    async def speak(body: SpeechRequest):
        try:
            audio = await voice.synthesize(body.message, body.language)
        except SpeechUnavailable as exc:
            raise HTTPException(503, str(exc)) from None
        return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    if serve_frontend and dist.is_dir():
        api.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return api

