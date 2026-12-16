"""Интеграционные проверки на локальной БД; не меняют базу знаний."""

import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import chats
import config
import db
import ollama_client
import rag
import server


pytestmark = pytest.mark.skipif(os.getenv("TEST_LOCAL_DB") != "1", reason="нужен TEST_LOCAL_DB=1")


@pytest.fixture
def voice_chat():
    db.init_schema()
    app = FastAPI()
    app.include_router(chats.router)
    app.add_api_route('/api/chat', server.chat, methods=['POST'])
    client = TestClient(app)
    chat = client.post("/api/chats", json={"kind": "voice"}).json()
    try:
        yield client, chat["id"]
    finally:
        client.delete(f"/api/chats/{chat['id']}")


def test_audio_and_degradation_note_survive_reload_and_delete(voice_chat):
    client, chat_id = voice_chat
    prefix = f"/api/chats/{chat_id}"
    message = client.post(prefix + "/messages", data={"role": "assistant", "text": "Ответ", "meta": '{"sources": []}'}).json()
    audio = b"RIFF0000WAVE" + b"\0" * 1000
    attached = client.post(prefix + f"/messages/{message['id']}/audio", files={"audio": ("answer.wav", audio, "audio/wav")})
    assert attached.status_code == 200
    assert client.get(attached.json()["audioUrl"]).content == audio
    note = "Синтез речи недоступен"
    assert client.patch(prefix + f"/messages/{message['id']}/note", json={"note": note}).status_code == 200
    saved = client.get(prefix).json()["messages"][0]
    assert saved["meta"] == {"sources": [], "note": note}
    assert saved["audioUrl"]
    assert client.delete(prefix).status_code == 200
    assert not (config.DATA_DIR / chat_id).exists()


def test_unknown_message_does_not_create_files_and_meta_must_be_object(voice_chat):
    client, chat_id = voice_chat
    response = client.post(f"/api/chats/{chat_id}/messages/missing/audio", files={"audio": ("a.wav", b"data")})
    assert response.status_code == 404
    assert not (config.DATA_DIR / chat_id).exists()
    response = client.post(f"/api/chats/{chat_id}/messages", data={"role": "user", "meta": "[]"})
    assert response.status_code == 400


def test_saved_voice_question_is_not_duplicated_and_survives_model_failure(voice_chat, monkeypatch):
    client, chat_id = voice_chat
    prefix = f"/api/chats/{chat_id}"
    question = "Что такое нейрон?"
    user = client.post(prefix + "/messages", data={"role": "user", "text": question},
                       files={"audio": ("question.webm", b"recorded audio", "audio/webm")}).json()
    def fail(_question):
        raise ollama_client.OllamaUnavailable("Модель недоступна")
    monkeypatch.setattr(rag, "rag_answer", fail)
    payload = {"message": question, "chatId": chat_id, "userMessageId": user["id"]}
    assert client.post("/api/chat", json=payload).status_code == 503
    messages = client.get(prefix).json()["messages"]
    assert len(messages) == 1
    assert client.get(messages[0]["audioUrl"]).content == b"recorded audio"
    monkeypatch.setattr(rag, "rag_answer", lambda _: {"answer": "Ответ", "sources": [],
        "refused": False, "timings": {"total": 0}})
    assert client.post("/api/chat", json=payload).status_code == 200
    assert [m["role"] for m in client.get(prefix).json()["messages"]] == ["user", "assistant"]


def test_saved_question_must_match_text_and_chat(voice_chat, monkeypatch):
    client, chat_id = voice_chat
    prefix = f"/api/chats/{chat_id}"
    user = client.post(prefix + "/messages", data={"role": "user", "text": "Исходный вопрос"}).json()
    monkeypatch.setattr(rag, "rag_answer", lambda _: pytest.fail("модель не должна вызываться"))
    assert client.post("/api/chat", json={"message": "Другой вопрос", "chatId": chat_id,
                                          "userMessageId": user["id"]}).status_code == 400
    assert client.post("/api/chat", json={"message": "Вопрос", "chatId": chat_id,
                                          "userMessageId": "missing"}).status_code == 404
    assert client.post("/api/chat", json={"message": "Вопрос", "userMessageId": user["id"]}).status_code == 400
