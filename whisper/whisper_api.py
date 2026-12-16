"""Локальный OpenAI-совместимый faster-whisper, отдельное окружение Python 3.12."""

import sys
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import config

from fastapi import FastAPI, File, Form, HTTPException, UploadFile

model = None
lock = threading.Lock()


@asynccontextmanager
async def lifespan(_app):
    global model
    from faster_whisper import WhisperModel
    from huggingface_hub import snapshot_download

    path = config.WHISPER_MODEL_PATH
    if not (path / "model.bin").is_file():
        print("[whisper] скачиваю faster-whisper-base", flush=True)
        snapshot_download("Systran/faster-whisper-base", local_dir=str(path))
    print(f"[whisper] загружаю {path} ({config.WHISPER_DEVICE})", flush=True)
    model = WhisperModel(str(path), device=config.WHISPER_DEVICE,
                         compute_type=config.WHISPER_COMPUTE_TYPE)
    print("[whisper] модель загружена", flush=True)
    yield
    model = None


app = FastAPI(title="Локальное распознавание речи", lifespan=lifespan)


@app.get("/models")
@app.get("/v1/models")
def models():
    if model is None:
        raise HTTPException(503, "Whisper ещё загружается")
    return {"object": "list", "data": [{"id": "whisper-local", "object": "model",
                                          "owned_by": "local"}]}


@app.post("/audio/transcriptions")
@app.post("/v1/audio/transcriptions")
def transcribe(file: UploadFile = File(...), language: str = Form(config.WHISPER_LANGUAGE)):
    if model is None:
        raise HTTPException(503, "Whisper ещё загружается")
    data = file.file.read(config.MAX_AUDIO_BYTES + 1)
    if not data:
        raise HTTPException(400, "Пустой аудиофайл")
    if len(data) > config.MAX_AUDIO_BYTES:
        raise HTTPException(413, "Аудиофайл слишком большой")
    # На Windows файл должен быть закрыт перед открытием декодером.
    name = None
    try:
        with tempfile.NamedTemporaryFile(suffix=Path(file.filename or "audio.wav").suffix,
                                         delete=False) as tmp:
            name = Path(tmp.name)
            tmp.write(data)
        with lock:
            segments, info = model.transcribe(str(name), language=language or config.WHISPER_LANGUAGE,
                                              beam_size=1, vad_filter=True)
            text = " ".join(segment.text.strip() for segment in segments).strip()
        return {"text": text, "language": info.language, "duration": info.duration}
    except Exception as error:
        print(f"[whisper] ошибка распознавания: {error}", flush=True)
        raise HTTPException(400, "Не удалось распознать запись") from error
    finally:
        if name is not None:
            name.unlink(missing_ok=True)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=config.WHISPER_PORT)
