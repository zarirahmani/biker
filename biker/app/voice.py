"""Voice layer: speech-to-text in, speech synthesis out.

Two thin proxy endpoints so provider API keys stay server-side:

  POST /stt   raw audio body (Content-Type: audio/webm | audio/mp4 | ...)
              -> {"text", "provider", "ms"}
  POST /tts   {"text"} -> audio/mpeg bytes (X-Provider / X-Ms headers)

Providers are swappable per request (`?provider=` on /stt, `"provider"` on
/tts) so voice variants can be A/B compared; defaults come from STT_PROVIDER /
TTS_PROVIDER. All calls go through httpx -- no extra SDK dependencies.
"""

import os
import re
import time

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

router = APIRouter()

TIMEOUT = httpx.Timeout(30.0)

# Biasing the recogniser toward place names riders actually say. Mis-heard
# destinations ("Camden Town" vs "Camden Market") are a voice-specific
# failure that text input never had.
STT_PROMPT = (
    "A cyclist in London asking for a bike route, e.g. to Camden Market, "
    "Shoreditch, Hackney Wick, Clapham Common, Regent's Park, King's Cross."
)

AUDIO_EXT = {"audio/webm": "webm", "audio/mp4": "mp4", "audio/ogg": "ogg",
             "audio/wav": "wav", "audio/mpeg": "mp3", "audio/x-m4a": "m4a"}


def _key(name: str) -> str:
    value = os.getenv(name, "")
    if not value:
        raise HTTPException(status_code=500, detail=f"{name} is not set in .env")
    return value


# --- Speech-to-text ---------------------------------------------------------

async def _stt_openai(audio: bytes, content_type: str) -> str:
    ext = AUDIO_EXT.get(content_type, "webm")
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {_key('OPENAI_API_KEY')}"},
            data={
                "model": os.getenv("OPENAI_STT_MODEL", "gpt-4o-mini-transcribe"),
                "language": "en",
                "prompt": STT_PROMPT,
            },
            files={"file": (f"speech.{ext}", audio, content_type)},
        )
    r.raise_for_status()
    return r.json()["text"]


async def _stt_deepgram(audio: bytes, content_type: str) -> str:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.post(
            "https://api.deepgram.com/v1/listen",
            params={
                "model": os.getenv("DEEPGRAM_MODEL", "nova-3"),
                "language": "en-GB",
                "smart_format": "true",
            },
            headers={"Authorization": f"Token {_key('DEEPGRAM_API_KEY')}",
                     "Content-Type": content_type},
            content=audio,
        )
    r.raise_for_status()
    return r.json()["results"]["channels"][0]["alternatives"][0]["transcript"]


STT_PROVIDERS = {"openai": _stt_openai, "deepgram": _stt_deepgram}


@router.post("/stt")
async def speech_to_text(request: Request, provider: str | None = None):
    provider = provider or os.getenv("STT_PROVIDER", "openai")
    if provider not in STT_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unknown STT provider: {provider}")
    audio = await request.body()
    if not audio:
        raise HTTPException(status_code=400, detail="Empty audio body")
    content_type = request.headers.get("content-type", "audio/webm").split(";")[0]

    t0 = time.perf_counter()
    try:
        text = await STT_PROVIDERS[provider](audio, content_type)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"{provider} STT: {exc.response.text}") from exc
    return {"text": text.strip(), "provider": provider,
            "ms": round((time.perf_counter() - t0) * 1000)}


# --- Text-to-speech ---------------------------------------------------------

def _speakable(text: str) -> str:
    """Strip markdown the agent writes for the chat bubble; it reads badly aloud."""
    text = re.sub(r"[*_#`>]+", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.MULTILINE)
    return re.sub(r"\s+", " ", text).strip()


async def _tts_openai(text: str) -> bytes:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.post(
            "https://api.openai.com/v1/audio/speech",
            headers={"Authorization": f"Bearer {_key('OPENAI_API_KEY')}"},
            json={
                "model": os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts"),
                "voice": os.getenv("OPENAI_TTS_VOICE", "alloy"),
                "input": text,
                "instructions": "Friendly local cyclist. Natural, brisk pace, British context.",
                "response_format": "mp3",
            },
        )
    r.raise_for_status()
    return r.content


async def _tts_elevenlabs(text: str) -> bytes:
    voice_id = os.getenv("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
            params={"output_format": "mp3_44100_128"},
            headers={"xi-api-key": _key("ELEVENLABS_API_KEY")},
            json={"text": text,
                  "model_id": os.getenv("ELEVENLABS_MODEL", "eleven_flash_v2_5")},
        )
    r.raise_for_status()
    return r.content


async def _tts_deepgram(text: str) -> bytes:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.post(
            "https://api.deepgram.com/v1/speak",
            params={"model": os.getenv("DEEPGRAM_TTS_MODEL", "aura-2-thalia-en"),
                    "encoding": "mp3"},
            headers={"Authorization": f"Token {_key('DEEPGRAM_API_KEY')}"},
            json={"text": text},
        )
    r.raise_for_status()
    return r.content


TTS_PROVIDERS = {"openai": _tts_openai, "elevenlabs": _tts_elevenlabs,
                 "deepgram": _tts_deepgram}


class TTSRequest(BaseModel):
    text: str
    provider: str | None = None


@router.post("/tts")
async def text_to_speech(req: TTSRequest):
    provider = req.provider or os.getenv("TTS_PROVIDER", "openai")
    if provider not in TTS_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unknown TTS provider: {provider}")
    text = _speakable(req.text)
    if not text:
        raise HTTPException(status_code=400, detail="Nothing to speak")

    t0 = time.perf_counter()
    try:
        audio = await TTS_PROVIDERS[provider](text)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"{provider} TTS: {exc.response.text}") from exc
    ms = round((time.perf_counter() - t0) * 1000)
    return Response(content=audio, media_type="audio/mpeg",
                    headers={"X-Provider": provider, "X-Ms": str(ms),
                             "Access-Control-Expose-Headers": "X-Provider, X-Ms"})
