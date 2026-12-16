"""Запуск из f5-tts/.venv. Вместо дорогой нейросети — генератор тестового сигнала."""

import io
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
np = pytest.importorskip("numpy", reason="нужно окружение f5-tts/.venv")
sf = pytest.importorskip("soundfile")
from fastapi.testclient import TestClient

import config
import tts_api


@pytest.fixture
def engine(tmp_path, monkeypatch):
    sample = tmp_path / "voice.wav"
    sample.touch()
    sample.with_suffix(".txt").write_text("Пример голоса", encoding="utf-8")
    monkeypatch.setattr(config, "TTS_VOICES_DIR", tmp_path)
    monkeypatch.setattr(config, "TTS_CHUNK_CHARS", 18)
    monkeypatch.setattr(tts_api, "engine", SimpleNamespace(ema_model=object(), vocoder=object(), mel_spec_type="vocos"))
    monkeypatch.setattr(tts_api, "references", {sample: (None, 24000, "Пример голоса. ", 5, 5)})
    calls = []
    def infer(ref, text, batches, *args, **kwargs):
        assert kwargs["streaming"] is True
        assert len(batches) == 1
        calls.extend(batches)
        yield np.full(240, 0.2, dtype=np.float32), 24000
    monkeypatch.setitem(sys.modules, "f5_tts.infer.utils_infer", SimpleNamespace(infer_batch_process=infer))
    return calls


def test_long_text_all_synthesized_and_pauses_inserted(engine):
    text = "Первое предложение. Второе предложение. Третье."
    response = TestClient(tts_api.app).post("/v1/audio/speech", json={
        "input": text, "voice": "missing-voice", "response_format": "mp3",
    })
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert " ".join(engine) == text
    assert all(len(chunk) <= 18 for chunk in engine)
    samples, rate = sf.read(io.BytesIO(response.content))
    assert rate == 24000
    assert len(samples) == len(engine) * 240 + (len(engine) - 1) * int(24000 * 0.12)


def test_requests_serialize_neural_inference(engine, monkeypatch):
    active, max_active = 0, 0
    counter_lock = threading.Lock()
    original = tts_api.synthesize
    def synthesize(body):
        nonlocal active, max_active
        with counter_lock:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.03)
        try:
            return original(body)
        finally:
            with counter_lock:
                active -= 1
    monkeypatch.setattr(tts_api, "synthesize", synthesize)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: TestClient(tts_api.app).post("/v1/audio/speech", json={"input": "Тест"}), range(2)))
    assert all(result.status_code == 200 for result in results)
    assert max_active == 1


def test_markup_only_is_rejected_before_inference(engine):
    response = TestClient(tts_api.app).post("/v1/audio/speech", json={"input": "<think>секрет</think> ** **"})
    assert response.status_code == 400
    assert engine == []


def test_overrange_output_is_not_clipped_to_pcm(engine, monkeypatch):
    def infer(*args, **kwargs):
        yield np.array([2., -2.] * 120, dtype=np.float32), 24000
    monkeypatch.setitem(sys.modules, "f5_tts.infer.utils_infer", SimpleNamespace(infer_batch_process=infer))
    result = tts_api.synthesize(tts_api.SpeechRequest(input="Тест"))
    wave, _ = sf.read(io.BytesIO(result))
    assert np.max(np.abs(wave)) == pytest.approx(.98, abs=.0001)


def test_russian_text_with_english_reference_stays_within_model_window(engine, monkeypatch):
    monkeypatch.setattr(config, "TTS_CHUNK_CHARS", 180)
    path = next(iter(tts_api.references))
    tts_api.references[path] = (None, 24000, "Short reference. ", 6, 6)
    durations = []
    def infer(*args, **kwargs):
        durations.append(kwargs["fix_duration"])
        yield np.ones(240, dtype=np.float32), 24000
    monkeypatch.setitem(sys.modules, "f5_tts.infer.utils_infer", SimpleNamespace(infer_batch_process=infer))
    response = TestClient(tts_api.app).post("/v1/audio/speech", json={"input": "Длинное предложение " * 25})
    assert response.status_code == 200
    assert len(durations) > 1
    assert max(durations) <= 22
