import io
import subprocess
import wave
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

import config
import speech


def wav_bytes():
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\0\0" * 1600)
    return output.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "WHISPER_URL", "http://127.0.0.1:9001")
    monkeypatch.setattr(config, "TTS_URL", "http://127.0.0.1:9002")
    app = FastAPI()
    app.include_router(speech.router)
    return TestClient(app)


@pytest.fixture
def upstream(monkeypatch):
    session = Mock()
    session.__enter__ = Mock(return_value=session)
    session.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(speech, "local_session", lambda: session)
    return session


def convert_audio(command, **kwargs):
    assert command[command.index("-i") + 1] != command[-1]
    assert command[command.index("-ar") + 1] == "16000"
    assert command[command.index("-ac") + 1] == "1"
    Path(command[-1]).write_bytes(wav_bytes())


def test_short_and_oversized_audio_rejected_before_conversion(client, monkeypatch):
    monkeypatch.setattr(config, "MAX_AUDIO_BYTES", 1000)
    assert client.post("/api/transcribe", files={"file": ("a.webm", b"x" * 199)}).status_code == 400
    assert client.post("/api/transcribe", files={"file": ("a.webm", b"x" * 1001)}).status_code == 413


def test_transcription_converts_audio_and_cleans_temp(client, upstream, monkeypatch):
    monkeypatch.setattr(speech.subprocess, "run", convert_audio)
    upstream.post.return_value = Mock(ok=True, json=lambda: {"text": "  Что такое нейрон?  "})
    result = client.post("/api/transcribe", files={"file": ("question.webm", b"x" * 500)})
    assert result.json() == {"text": "Что такое нейрон?"}
    kwargs = upstream.post.call_args.kwargs
    assert kwargs["data"] == {"language": "ru"}
    assert kwargs["timeout"] == 180
    assert kwargs["files"]["file"][1].closed
    assert list((config.DATA_DIR / "tmp").iterdir()) == []


@pytest.mark.parametrize("reply, status", [({"text": " "}, 400), ({"unexpected": True}, 503)])
def test_invalid_transcript_and_silence(client, upstream, monkeypatch, reply, status):
    monkeypatch.setattr(speech.subprocess, "run", convert_audio)
    upstream.post.return_value = Mock(ok=True, json=lambda: reply)
    assert client.post("/api/transcribe", files={"file": ("a.webm", b"x" * 500)}).status_code == status
    assert not list((config.DATA_DIR / "tmp").iterdir())


def test_whisper_failure_is_503_and_temp_removed(client, upstream, monkeypatch):
    monkeypatch.setattr(speech.subprocess, "run", convert_audio)
    upstream.post.side_effect = requests.Timeout()
    assert client.post("/api/transcribe", files={"file": ("a.webm", b"x" * 500)}).status_code == 503
    assert not list((config.DATA_DIR / "tmp").iterdir())


@pytest.mark.parametrize("error, status", [(FileNotFoundError(), 503),
    (subprocess.CalledProcessError(1, "ffmpeg"), 400), (subprocess.TimeoutExpired("ffmpeg", 60), 400)])
def test_conversion_errors(client, monkeypatch, error, status):
    def fail(*args, **kwargs):
        raise error
    monkeypatch.setattr(speech.subprocess, "run", fail)
    assert client.post("/api/transcribe", files={"file": ("a.webm", b"x" * 500)}).status_code == status
    assert not list((config.DATA_DIR / "tmp").iterdir())


def test_tts_returns_wav_and_disables_timeout(client, upstream):
    upstream.post.return_value = Mock(ok=True, content=wav_bytes())
    result = client.post("/api/tts", json={"text": "Тест"})
    assert result.status_code == 200
    assert result.headers["content-type"] == "audio/wav"
    assert result.content == wav_bytes()
    assert upstream.post.call_args.kwargs["timeout"] is None


def test_tts_rejects_empty_text_and_forwards_service_detail(client, upstream):
    assert client.post("/api/tts", json={"text": "  "}).status_code == 400
    upstream.post.assert_not_called()
    upstream.post.return_value = Mock(ok=False, json=lambda: {"detail": "Не найден образец"})
    result = client.post("/api/tts", json={"text": "Тест"})
    assert result.status_code == 503
    assert result.json()["detail"] == "Не найден образец"


def test_tts_refuses_invalid_audio(client, upstream):
    upstream.post.return_value = Mock(ok=True, content=b"an html error page")
    assert client.post("/api/tts", json={"text": "Тест"}).status_code == 503


def test_local_session_ignores_proxy_environment(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://nonexistent-proxy:9999")
    with speech.local_session() as session:
        assert session.trust_env is False
