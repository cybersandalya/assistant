from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import whisper_api
from speech_text import choose_voice, clean_text, text_chunks, voice_files


def test_text_keeps_all_sentences_and_splits_long_words():
    text = clean_text("<think>скрыто</think>**Первое** предложение. Второе! " + "а" * 400)
    chunks = text_chunks(text, 180)
    assert all(0 < len(chunk) <= 180 for chunk in chunks)
    assert "".join(chunks).replace(" ", "") == text.replace(" ", "")
    assert "скрыто" not in text


def test_unknown_voice_uses_fallback_and_requires_pairs(tmp_path):
    for name in ("ru.wav", "ru.txt", "incomplete.wav"):
        (tmp_path / name).touch()
    voices = voice_files(tmp_path)
    assert set(voices) == {"ru"}
    assert choose_voice("unknown", voices) == tmp_path / "ru.wav"
    with pytest.raises(ValueError, match="Нет образцов"):
        choose_voice("ru", {})


def test_whisper_aliases_and_temporary_file_cleanup(monkeypatch):
    seen = []
    def transcribe(path, **kwargs):
        assert Path(path).is_file()
        assert Path(path).suffix == ".webm"
        assert kwargs == {"language": "ru", "beam_size": 1, "vad_filter": True}
        seen.append(Path(path))
        return iter([SimpleNamespace(text=" Привет "), SimpleNamespace(text="мир")]), SimpleNamespace(language="ru", duration=1.2)
    monkeypatch.setattr(whisper_api, "model", SimpleNamespace(transcribe=transcribe))
    client = TestClient(whisper_api.app)
    for prefix in ("", "/v1"):
        assert client.get(prefix + "/models").json()["data"][0]["id"] == "whisper-local"
        result = client.post(prefix + "/audio/transcriptions", files={"file": ("a.webm", b"audio")})
        assert result.json() == {"text": "Привет мир", "language": "ru", "duration": 1.2}
    assert all(not path.exists() for path in seen)


def test_whisper_failed_decoder_still_cleans_upload(monkeypatch):
    seen = []
    def transcribe(path, **kwargs):
        seen.append(Path(path))
        raise ValueError("invalid recording")
    monkeypatch.setattr(whisper_api, "model", SimpleNamespace(transcribe=transcribe))
    result = TestClient(whisper_api.app).post("/v1/audio/transcriptions", files={"file": ("a.wav", b"bad")})
    assert result.status_code == 400
    assert seen and not seen[0].exists()
