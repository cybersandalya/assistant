"""Persistent avatar jobs. Heavy work runs in a single background slot."""
import json
import logging
import shutil
import threading
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse

import avatar_render
import chats
import config
import db
import rag
import speech

router = APIRouter(prefix="/api/avatar", tags=["avatar"])
slot = threading.Semaphore(1)
log = logging.getLogger(__name__)


def init_jobs():
    with db.cursor() as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, state TEXT NOT NULL DEFAULT 'queued',
            transcript TEXT NOT NULL DEFAULT '', answer TEXT NOT NULL DEFAULT '',
            progress_done INTEGER NOT NULL DEFAULT 0, progress_total INTEGER NOT NULL DEFAULT 0,
            chat_id TEXT REFERENCES chats(id), message_id TEXT REFERENCES messages(id),
            video_name TEXT, error TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now())""")
        cur.execute("""UPDATE jobs SET state='error', error='Задача прервана рестартом шлюза',
            updated_at=now() WHERE state NOT IN ('done','error')""")


def update(job_id, **values):
    allowed = {"state", "transcript", "answer", "progress_done", "progress_total",
               "chat_id", "message_id", "video_name", "error"}
    if not values or not values.keys() <= allowed:
        raise ValueError("Unknown job fields")
    with db.cursor() as cur:
        cur.execute("UPDATE jobs SET " + ", ".join(f"{key}=%s" for key in values)
                    + ", updated_at=now() WHERE id=%s", (*values.values(), job_id))


def serialize(row):
    return {"jobId": row["id"], "state": row["state"], "transcript": row["transcript"],
            "answer": row["answer"], "progress": {"done": row["progress_done"], "total": row["progress_total"]},
            "chatId": row["chat_id"], "error": row["error"],
            "videoUrl": f"/api/media/{row['chat_id']}/{row['message_id']}/video" if row["video_name"] else None}


@router.get("/job/{job_id}")
def get_job(job_id: str):
    with db.cursor(dict_rows=True) as cur:
        cur.execute("SELECT * FROM jobs WHERE id=%s", (job_id,))
        row = cur.fetchone()
    if row is None:
        raise HTTPException(404, "Задача не найдена")
    return serialize(row)


@router.get("/session")
def session():
    chat = chats.create_chat("avatar", "Аватар")
    with db.cursor(dict_rows=True) as cur:
        cur.execute("SELECT * FROM jobs WHERE state NOT IN ('done','error') ORDER BY created_at LIMIT 1")
        active = cur.fetchone()
        if active is None:
            cur.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT 1")
            active = cur.fetchone()
    return {"chat": chats.read_chat(chat["id"]), "job": serialize(active) if active else None,
            "maxSeconds": config.AVATAR_MAX_SECONDS,
            "faces": {name: avatar_render.clip_path(name).is_file() for name in ("neutral", "thinking", "photo")}}


@router.get("/clip/{name}")
def clip(name: str):
    try:
        path = avatar_render.clip_path(name)
    except ValueError:
        raise HTTPException(404, "Неизвестный вариант лица")
    if not path.is_file():
        raise HTTPException(404, "Заготовка лица ещё не добавлена")
    return FileResponse(path)


class AvatarRequest(BaseModel):
    text: str = Field(min_length=1, max_length=config.MAX_QUESTION_CHARS)
    voice: Literal["neutral", "thinking", "photo"] = "photo"


@router.post("/start")
def start(body: AvatarRequest):
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Введите вопрос аватару")
    problem = avatar_render.readiness(body.voice)
    if problem:
        raise HTTPException(503, problem)
    if not config.TTS_URL:
        raise HTTPException(503, "Для аватара нужен сервис F5-TTS")
    job_id = chats.new_id()
    folder = config.DATA_DIR / "tmp" / ("avatar-" + job_id)
    folder.mkdir(parents=True)
    try:
        with db.cursor() as cur:
            cur.execute("INSERT INTO jobs (id, transcript) VALUES (%s, %s)", (job_id, text))
        threading.Thread(target=work, args=(job_id, body.voice, text, folder), daemon=True,
                         name=f"avatar-{job_id}").start()
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return {"jobId": job_id}


def work(job_id, face, transcript, folder):
    assistant = None
    chat_id = None
    try:
        with slot:
            chat_id = chats.create_chat("avatar", "Аватар")["id"]
            destination = chats.chat_dir(chat_id)
            destination.mkdir(parents=True, exist_ok=True)
            chats.add_message(chat_id, "user", transcript)
            update(job_id, state="thinking", transcript=transcript, chat_id=chat_id)
            result = rag.rag_answer(transcript)
            answer = result["answer"]
            assistant = chats.add_message(chat_id, "assistant", answer,
                meta={"sources": result["sources"], "mode": "rag", "jobId": job_id})
            update(job_id, state="speaking", answer=answer, message_id=assistant["id"])
            wav = folder / "answer.wav"
            wav.write_bytes(speech.tts(speech.SpeechRequest(text=answer)).body)
            update(job_id, state="syncing")
            video = avatar_render.render(wav, face, folder,
                lambda done, total: update(job_id, progress_done=done, progress_total=total))
            video_name = assistant["id"] + ".mp4"
            shutil.copyfile(video, destination / video_name)
            with db.cursor() as cur:
                cur.execute("UPDATE messages SET meta=meta || %s::jsonb WHERE id=%s",
                            (json.dumps({"video": video_name}), assistant["id"]))
            update(job_id, state="done", video_name=video_name)
    except Exception as exc:
        log.exception("Avatar job %s failed", job_id)
        error = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
        error = error[:1000] if isinstance(exc, (RuntimeError, HTTPException)) else "Не удалось обработать аватар. Подробности в журнале шлюза."
        try:
            update(job_id, state="error", error=error)
            if assistant:
                chats.update_note(chat_id, assistant["id"], chats.MessageNote(note=error))
        except Exception:
            log.exception("Could not persist avatar error %s", job_id)
    finally:
        try:
            render_logs = sorted(folder.glob("part-*/wav2lip.log"))
            if render_logs:
                logs = config.DATA_DIR / "logs"
                logs.mkdir(exist_ok=True)
                with (logs / f"avatar-{job_id}.log").open("w", encoding="utf-8") as output:
                    for render_log in render_logs:
                        output.write(f"\n=== {render_log.parent.name} ===\n")
                        output.write(render_log.read_text(encoding="utf-8"))
        finally:
            shutil.rmtree(folder, ignore_errors=True)
