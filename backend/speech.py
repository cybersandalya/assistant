"""Шлюз к локальным ASR/TTS. Тяжёлые библиотеки сюда не импортируются."""

import subprocess
import tempfile
from pathlib import Path

import requests
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

import config

router = APIRouter(prefix="/api", tags=["speech"])


def local_session():
    session = requests.Session()
    session.trust_env = False
    return session


def service_error(response, service):
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if not isinstance(detail, str):
        detail = f"{service} вернул ошибку {response.status_code}"
    raise HTTPException(503, detail)


@router.post("/transcribe")
def transcribe(file: UploadFile = File(...)):
    if not config.WHISPER_URL:
        raise HTTPException(503, "Whisper не подключён")
    data = file.file.read(config.MAX_AUDIO_BYTES + 1)
    if len(data) < 200:
        raise HTTPException(400, "Запись слишком короткая")
    if len(data) > config.MAX_AUDIO_BYTES:
        raise HTTPException(413, "Аудиофайл слишком большой")

    tmp = config.DATA_DIR / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="asr-", dir=tmp) as folder:
        source = Path(folder) / ("input" + (Path(file.filename or "audio.webm").suffix or ".webm"))
        wav = Path(folder) / "converted.wav"
        source.write_bytes(data)
        try:
            subprocess.run(
                [config.FFMPEG_BIN, "-nostdin", "-y", "-v", "error", "-i", str(source),
                 "-vn", "-ac", "1", "-ar", "16000", str(wav)],
                check=True, capture_output=True, timeout=60,
            )
        except FileNotFoundError:
            raise HTTPException(503, "Не найден ffmpeg. Установите его или задайте FFMPEG_BIN в .env")
        except subprocess.TimeoutExpired:
            raise HTTPException(400, "Не удалось обработать запись за минуту")
        except subprocess.CalledProcessError:
            raise HTTPException(400, "Не удалось прочитать аудиофайл")
        try:
            with local_session() as session, wav.open("rb") as audio:
                response = session.post(
                    f"{config.WHISPER_URL}/v1/audio/transcriptions",
                    files={"file": ("input.wav", audio, "audio/wav")},
                    data={"language": config.WHISPER_LANGUAGE}, timeout=config.TRANSCRIBE_TIMEOUT,
                )
        except requests.RequestException:
            raise HTTPException(503, "Whisper не отвечает. Проверьте сервис на порту 9001")
        if not response.ok:
            service_error(response, "Whisper")
        try:
            text = response.json()["text"].strip()
        except (ValueError, KeyError, TypeError, AttributeError):
            raise HTTPException(503, "Whisper вернул некорректный ответ")
        if not text:
            raise HTTPException(400, "Не расслышала, скажи ещё раз")
        return {"text": text}


class SpeechRequest(BaseModel):
    text: str
    voice: str = config.TTS_VOICE


@router.post("/tts")
def tts(body: SpeechRequest):
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Пустой текст для озвучки")
    if len(text) > config.TTS_MAX_CHARS:
        raise HTTPException(400, f"Текст длиннее {config.TTS_MAX_CHARS} символов")
    if not config.TTS_URL:
        raise HTTPException(503, "Синтез речи не подключён")
    try:
        with local_session() as session:
            response = session.post(
                f"{config.TTS_URL}/v1/audio/speech",
                json={"model": "f5-tts", "input": text, "voice": body.voice,
                      "response_format": "wav"}, timeout=None,
            )
    except requests.RequestException:
        raise HTTPException(503, "Сервис синтеза речи не отвечает. Текст ответа сохранён")
    if not response.ok:
        service_error(response, "Синтез речи")
    if not response.content.startswith(b"RIFF") or response.content[8:12] != b"WAVE":
        raise HTTPException(503, "Сервис синтеза речи вернул некорректный WAV")
    return Response(response.content, media_type="audio/wav")
