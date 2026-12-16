"""F5-TTS на CPU: последовательный синтез под lock, WAV через soundfile."""

import io
import os
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import config

# Обязательно до torch/numpy/F5.
os.environ["OMP_NUM_THREADS"] = str(config.TTS_THREADS)
os.environ["MKL_NUM_THREADS"] = str(config.TTS_THREADS)

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from speech_text import choose_voice, clean_text, text_chunks, voice_files

engine = None
lock = threading.Lock()
references = {}


def load_engine():
    import numpy as np
    import soundfile as sf
    import torch
    import torchaudio

    torch.set_num_threads(config.TTS_THREADS)
    torch.set_num_interop_threads(1)
    torch.set_float32_matmul_precision("high")

    def soundfile_load(path, *args, **kwargs):
        start = kwargs.get("frame_offset", 0)
        frames = kwargs.get("num_frames", -1)
        audio, sr = sf.read(path, start=start, frames=frames, dtype="float32", always_2d=True)
        tensor = torch.from_numpy(np.ascontiguousarray(audio.T))
        return (tensor if kwargs.get("channels_first", True) else tensor.T), sr

    torchaudio.load = soundfile_load
    from f5_tts.api import F5TTS
    from f5_tts.infer import utils_infer
    utils_infer.torchaudio.load = soundfile_load

    checkpoint = config.TTS_CKPT_FILE
    if not checkpoint.is_file():
        print(f"[tts] чекпоинт {checkpoint} отсутствует; загружаю базовую F5TTS_v1_Base", flush=True)
    return F5TTS(model=config.TTS_MODEL if checkpoint.is_file() else "F5TTS_v1_Base",
                 ckpt_file=str(checkpoint) if checkpoint.is_file() else "",
                 vocab_file=config.TTS_VOCAB_FILE if checkpoint.is_file() else "",
                 vocoder_local_path=config.TTS_VOCODER_PATH or None,
                 device=config.TTS_DEVICE)


@asynccontextmanager
async def lifespan(_app):
    global engine
    with lock:
        print(f"[tts] загружаю модель ({config.TTS_DEVICE}, потоков {config.TTS_THREADS})", flush=True)
        if not voice_files(config.TTS_VOICES_DIR):
            raise RuntimeError("Нет образца голоса: положите WAV + TXT в f5-tts/voices")
        engine = load_engine()
        # Заготовки готовим сейчас: никакой загрузки ASR на первом запросе.
        reference(choose_voice(config.TTS_VOICE, voice_files(config.TTS_VOICES_DIR)))
        print("[tts] модель загружена", flush=True)
    yield
    engine = None
    references.clear()


app = FastAPI(title="Локальный F5-TTS", lifespan=lifespan)


def reference(path):
    if path in references:
        return references[path]
    import torch
    import torchaudio

    audio, sr = torchaudio.load(str(path))
    audio = audio.mean(dim=0, keepdim=True)
    text = path.with_suffix(".txt").read_text(encoding="utf-8-sig").strip()
    if not text:
        raise ValueError(f"Нужна точная расшифровка в {path.with_suffix('.txt').name}")
    if not text or not torch.isfinite(audio).all() or audio.square().mean().item() < 1e-10:
        raise ValueError(f"Пустой текст или тишина в образце {path.name}")
    if config.TTS_REF_SECONDS <= 0:
        raise ValueError("TTS_REF_SECONDS должен быть положительным")
    if audio.shape[-1] / sr > config.TTS_REF_SECONDS:
        raise ValueError(
            f"Образец {path.name} длиннее TTS_REF_SECONDS={config.TTS_REF_SECONDS}. "
            "Подготовьте целую фразу с точной расшифровкой или увеличьте лимит; "
            "автоматическая обрезка может испортить голос.")
    ref_duration = audio.shape[-1] / sr
    if ref_duration >= 22:
        raise ValueError("Образец голоса должен быть короче 22 секунд; уменьшите TTS_REF_SECONDS")
    references[path] = (audio, sr, text.rstrip(".!? ") + ". ", ref_duration, ref_duration)
    return references[path]


@app.get("/health")
def health():
    if engine is None:
        raise HTTPException(503, "Модель синтеза речи ещё загружается")
    return {"status": "ok", "model": "f5-tts", "device": config.TTS_DEVICE}


@app.get("/v1/models")
def models():
    return {"object": "list", "data": [{"id": "f5-tts", "object": "model", "owned_by": "local"}]}


@app.get("/v1/audio/voices")
def voices():
    return {"voices": [{"id": name} for name in voice_files(config.TTS_VOICES_DIR)]}


class SpeechRequest(BaseModel):
    model: str = "f5-tts"
    input: str = Field(min_length=1, max_length=config.TTS_MAX_CHARS)
    voice: str = config.TTS_VOICE
    speed: float = Field(default=config.TTS_SPEED, ge=0.25, le=4)
    response_format: Literal["wav", "flac", "pcm", "mp3"] = "wav"


def synthesize(body):
    import numpy as np
    import soundfile as sf
    from f5_tts.infer.utils_infer import infer_batch_process

    text = clean_text(body.input)
    if not text:
        raise HTTPException(400, "После очистки не осталось текста для озвучки")
    path = choose_voice(body.voice, voice_files(config.TTS_VOICES_DIR))
    audio, sr, ref_text, full_duration, ref_duration = reference(path)
    waves = []
    # F5 оценивает длительность по UTF-8 байтам. С английским образцом
    # 180 русских символов иначе могут дать десятки секунд в одном окне.
    max_bytes = max(1, int((22 - ref_duration) * len(ref_text.encode("utf-8"))
                           / full_duration * body.speed))
    bytes_per_char = max(len(char.encode("utf-8")) for char in text)
    limit = min(config.TTS_CHUNK_CHARS, max(1, max_bytes // bytes_per_char))
    chunks = text_chunks(text, limit)
    for index, chunk in enumerate(chunks):
        print(f"[tts] фрагмент {index + 1}/{len(chunks)}", flush=True)
        # streaming=True выбирает последовательную ветку F5 без ThreadPoolExecutor.
        duration = ref_duration + full_duration * len(chunk.encode("utf-8")) / len(ref_text.encode("utf-8")) / body.speed
        started = time.perf_counter()
        step = 0
        def report_step(_module, _inputs, _output):
            nonlocal step
            step += 1
            print(f"[tts] шаг {step}/{config.TTS_NFE_STEP} · {time.perf_counter() - started:.1f} с", flush=True)
        transformer = getattr(engine.ema_model, "transformer", None)
        hook = transformer.register_forward_hook(report_step) if transformer is not None else None
        try:
            parts = list(infer_batch_process(
                (audio, sr), ref_text, [chunk], engine.ema_model, engine.vocoder,
                mel_spec_type=engine.mel_spec_type, progress=None, streaming=True,
                nfe_step=config.TTS_NFE_STEP, cfg_strength=config.TTS_CFG_STRENGTH,
                speed=body.speed, fix_duration=duration, device=config.TTS_DEVICE,
            ))
        finally:
            if hook is not None:
                hook.remove()
        print(f"[tts] фрагмент готов за {time.perf_counter() - started:.1f} с", flush=True)
        if not parts:
            raise ValueError("Модель не создала аудио")
        rate = parts[0][1]
        if waves:
            waves.append(np.zeros(int(rate * 0.12), dtype=np.float32))
        waves.append(np.concatenate([part[0] for part in parts]))
    result = np.concatenate(waves)
    if not result.size or not np.isfinite(result).all():
        raise ValueError("Модель создала некорректное аудио")
    # Avoid PCM clipping if a generated transient exceeds full scale.
    peak = float(np.max(np.abs(result)))
    if peak > 0.98:
        result *= 0.98 / peak
    output = io.BytesIO()
    sf.write(output, result, rate, format="WAV", subtype="PCM_16")
    return output.getvalue()


@app.post("/v1/audio/speech")
def speech(body: SpeechRequest):
    if engine is None:
        raise HTTPException(503, "Модель синтеза речи ещё загружается")
    if body.model != "f5-tts":
        raise HTTPException(404, "Доступна только модель f5-tts")
    try:
        with lock:
            wav = synthesize(body)
        return Response(wav, media_type="audio/wav")
    except HTTPException:
        raise
    except Exception as error:
        print(f"[tts] ошибка синтеза: {error}", flush=True)
        raise HTTPException(503, "Не удалось озвучить ответ. Проверьте образец голоса и чекпоинт") from error


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=config.TTS_PORT)
