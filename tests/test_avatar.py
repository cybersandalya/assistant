import io
import os
import threading
import time
import uuid

import pytest
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.testclient import TestClient
from psycopg2 import sql

import avatar_jobs as jobs
import config
import db
import chats


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    if os.getenv('TEST_LOCAL_DB') != '1':
        pytest.skip('нужен TEST_LOCAL_DB=1')
    original = db.connect
    schema = 'test_avatar_' + uuid.uuid4().hex
    with db.cursor() as cur:
        cur.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    def connect():
        conn = original()
        with conn.cursor() as cur:
            cur.execute(sql.SQL('SET search_path TO {}, public').format(sql.Identifier(schema)))
        return conn
    monkeypatch.setattr(db, 'connect', connect)
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    db.init_schema()
    jobs.init_jobs()
    app = FastAPI()
    app.include_router(jobs.router)
    app.include_router(chats.router)
    yield TestClient(app)
    monkeypatch.setattr(db, 'connect', original)
    with db.cursor() as cur:
        cur.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def wait_done(client, job_id):
    for _ in range(200):
        job = client.get('/api/avatar/job/' + job_id).json()
        if job['state'] in ('done', 'error'):
            return job
        time.sleep(.02)
    pytest.fail('job did not finish')


def test_background_queue_preserves_messages_when_tts_fails(isolated, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    monkeypatch.setattr(jobs.avatar_render, 'readiness', lambda _: None)
    calls = []
    def answer(_):
        calls.append('llm')
        entered.set()
        assert release.wait(5)
        return {'answer': 'Ответ', 'sources': []}
    monkeypatch.setattr(jobs.rag, 'rag_answer', answer)
    monkeypatch.setattr(jobs.speech, 'transcribe', lambda _: pytest.fail('Whisper is not used'))
    def fail(_):
        raise HTTPException(503, 'TTS недоступен')
    monkeypatch.setattr(jobs.speech, 'tts', fail)
    def start():
        return isolated.post('/api/avatar/start', json={'text': 'Вопрос', 'voice': 'photo'}).json()['jobId']
    first = start()
    assert entered.wait(2)
    second = start()
    assert isolated.get('/api/avatar/job/' + second).json()['state'] == 'queued'
    assert len(calls) == 1
    release.set()
    assert wait_done(isolated, first)['error'] == 'TTS недоступен'
    assert wait_done(isolated, second)['state'] == 'error'
    session = isolated.get('/api/avatar/session').json()
    messages = session['chat']['messages']
    assert [m['role'] for m in messages] == ['user', 'assistant', 'user', 'assistant']
    assert messages[1]['text'] == 'Ответ'
    assert messages[1]['meta']['note'] == 'TTS недоступен'
    assert messages[0]['audioUrl'] is None
    assert isolated.delete('/api/chats/' + session['chat']['id']).status_code == 400


def test_restart_and_success_media(isolated, monkeypatch, tmp_path):
    with db.cursor() as cur:
        cur.execute("INSERT INTO jobs(id,state) VALUES ('abandoned','speaking')")
    jobs.init_jobs()
    assert 'рестартом' in isolated.get('/api/avatar/job/abandoned').json()['error']
    monkeypatch.setattr(jobs.speech, 'transcribe', lambda _: {'text': 'Привет'})
    monkeypatch.setattr(jobs.rag, 'rag_answer', lambda _: {'answer': 'Ответ', 'sources': []})
    monkeypatch.setattr(jobs.speech, 'tts', lambda _: type('Audio', (), {'body': b'RIFF0000WAVE'})())
    def render(wav, face, folder, progress):
        progress(1, 2); progress(2, 2)
        path = folder / 'output.mp4'
        path.write_bytes(b'test video')
        return path
    monkeypatch.setattr(jobs.avatar_render, 'render', render)
    folder = tmp_path / 'tmp' / 'avatar-success'
    folder.mkdir(parents=True)
    source = folder / 'input.webm'
    source.write_bytes(b'audio')
    with db.cursor() as cur:
        cur.execute("INSERT INTO jobs(id) VALUES ('success')")
    jobs.work('success', 'photo', 'Привет', folder)
    job = isolated.get('/api/avatar/job/success').json()
    assert job['state'] == 'done'
    assert job['progress'] == {'done': 2, 'total': 2}
    assert isolated.get(job['videoUrl']).content == b'test video'
    assert not folder.exists()
    jobs.init_jobs()
    assert isolated.get('/api/avatar/job/success').json()['state'] == 'done'


def test_upload_validation_and_missing_face(monkeypatch):
    app = FastAPI(); app.include_router(jobs.router)
    client = TestClient(app)
    monkeypatch.setattr(jobs.avatar_render, 'readiness', lambda _: 'Нет лица')
    assert client.post('/api/avatar/start', json={'text': '   '}).status_code == 400
    assert client.post('/api/avatar/start', json={'text': 'Вопрос', 'voice':'../face'}).status_code == 422
    assert client.post('/api/avatar/start', json={'text': 'Вопрос'}).json()['detail'] == 'Нет лица'
