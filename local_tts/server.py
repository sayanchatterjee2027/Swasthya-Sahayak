"""Optional local Indic-Speak text-to-speech service for Swasthya Sahayak.

Run this service separately from the main FastAPI application:
    uvicorn server:app --host 127.0.0.1 --port 8765
"""
import io
import os
import sys
import threading
from functools import lru_cache
from pathlib import Path
from typing import Literal

import numpy as np
import soundfile as sf
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from huggingface_hub import snapshot_download
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

MODEL_ID = os.getenv("INDIC_SPEAK_MODEL", "bodhan-ai/indic-speak")
HF_TOKEN = os.getenv("HF_TOKEN")
SAMPLE_RATE = 24000

# One natural, friendly default voice per language. These names are from the
# official model card's speaker list; users can change them after local testing.
SPEAKERS = {
    "en": "Kavya", "hi": "Kavya", "bn": "Ishita", "mr": "Anagha",
    "te": "Sravani", "ta": "Anitha", "gu": "Dhara", "ur": "Saba",
    "kn": "Deepika", "or": "Itishree", "ml": "Lakshmi", "pa": "Kaur",
    "as": "Prastuti", "ne": "Srijana", "kok": "Anjali", "mai": "Vaidehi",
    "mni": "Thoibi", "sa": "Bharati", "sat": "Phulmani", "sd": "Moomal",
    "ks": "Zoon", "brx": "Sansuma", "doi": "Preeti",
}
SUPPORTED = set(SPEAKERS)
_model_lock = threading.Lock()


class SpeechRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    language: str = Field(min_length=2, max_length=8)


@lru_cache(maxsize=1)
def load_tts():
    """Download the gated model once and keep it loaded for this process."""
    if not HF_TOKEN:
        raise RuntimeError(
            "Set HF_TOKEN after accepting the Indic-Speak model conditions on Hugging Face."
        )
    model_dir = snapshot_download(repo_id=MODEL_ID, token=HF_TOKEN)
    if model_dir not in sys.path:
        sys.path.insert(0, model_dir)
    from inference import TTS  # provided by the model repository
    return TTS(model_dir)


def synthesize(text: str, language: str) -> bytes:
    with _model_lock:
        tts = load_tts()
        audio = tts(
            text,
            speaker=SPEAKERS[language],
            style="warm, friendly, calm conversational healthcare assistant",
        )
    samples = np.asarray(audio, dtype=np.float32).squeeze()
    if samples.ndim != 1 or samples.size == 0:
        raise RuntimeError("Indic-Speak returned empty or invalid audio.")
    buffer = io.BytesIO()
    sf.write(buffer, samples, SAMPLE_RATE, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


app = FastAPI(title="Swasthya Sahayak local Indic-Speak service")


@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL_ID, "loaded": load_tts.cache_info().currsize > 0}


@app.post("/warmup")
async def warmup():
    try:
        await run_in_threadpool(load_tts)
    except Exception as exc:
        raise HTTPException(503, str(exc)[:400]) from exc
    return {"status": "ready", "model": MODEL_ID}


@app.post("/synthesize")
async def generate_speech(payload: SpeechRequest):
    language = payload.language.lower()
    if language not in SUPPORTED:
        raise HTTPException(422, "This language is not listed in the Indic-Speak voice map.")
    try:
        audio = await run_in_threadpool(synthesize, payload.text.strip(), language)
    except Exception as exc:
        raise HTTPException(503, str(exc)[:400]) from exc
    return Response(content=audio, media_type="audio/wav",
                    headers={"Cache-Control": "no-store", "Content-Disposition": "inline; filename=indic-speak.wav"})
