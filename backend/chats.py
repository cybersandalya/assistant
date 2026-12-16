"""
История чатов: CRUD чатов и сообщений, хранение и раздача медиафайлов.

В базе хранятся только имена файлов, сами файлы лежат в
data/<chat_id>/<message_id><расширение>.
"""

import json
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import config
import db

router = APIRouter(prefix="/api", tags=["chats"])

KINDS = ("text", "voice", "photo", "avatar")
LISTED_KINDS = ("text", "voice", "photo")       # чат аватара в списке не показываем
PLACEHOLDER_TITLES = {"", "Новый чат", "Голосовое", "Фото"}
TITLE_LIMIT = 72
MAX_UPLOAD_BYTES = 25 * 1024 * 1024

MEDIA_TYPES = {
    ".wav": "audio/wav", ".webm": "audio/webm", ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif",
    ".mp4": "video/mp4",
}


def new_id() -> str:
    return uuid.uuid4().hex


def chat_dir(chat_id: str) -> Path:
    return config.DATA_DIR / chat_id


def make_title(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= TITLE_LIMIT else text[: TITLE_LIMIT - 1].rstrip() + "…"


# --- сериализация ------------------------------------------------------------

def _media_url(chat_id: str, message_id: str, kind: str) -> str:
    return f"/api/media/{chat_id}/{message_id}/{kind}"


def serialize_message(row: dict) -> dict:
    meta = row["meta"] or {}
    return {
        "id": row["id"],
        "chatId": row["chat_id"],
        "role": row["role"],
        "text": row["text"],
        "meta": meta,
        "createdAt": row["created_at"].isoformat(),
        "audioUrl": _media_url(row["chat_id"], row["id"], "audio") if row["audio_name"] else None,
        "imageUrl": _media_url(row["chat_id"], row["id"], "image") if row["image_name"] else None,
        "videoUrl": _media_url(row["chat_id"], row["id"], "video") if meta.get("video") else None,
    }


def serialize_chat(row: dict) -> dict:
    return {
        "id": row["id"],
        "kind": row["kind"],
        "title": row["title"] or "Новый чат",
        "createdAt": row["created_at"].isoformat(),
        "updatedAt": row["updated_at"].isoformat(),
    }


# --- операции, которыми пользуется и шлюз ------------------------------------

def get_chat(chat_id: str) -> dict | None:
    with db.cursor(dict_rows=True) as cur:
        cur.execute("SELECT * FROM chats WHERE id = %s", (chat_id,))
        return cur.fetchone()


def get_message(chat_id: str, message_id: str) -> dict | None:
    with db.cursor(dict_rows=True) as cur:
        cur.execute("SELECT * FROM messages WHERE id = %s AND chat_id = %s", (message_id, chat_id))
        return cur.fetchone()


def create_chat(kind: str, title: str = "") -> dict:
    if kind not in KINDS:
        raise HTTPException(400, f"Неизвестный тип чата: {kind}")

    with db.cursor(dict_rows=True) as cur:
        if kind == "avatar":
            cur.execute("SELECT pg_advisory_xact_lock(7231801)")
            cur.execute("SELECT * FROM chats WHERE kind = 'avatar'")
            existing = cur.fetchone()
            if existing:
                return existing
        cur.execute(
            "INSERT INTO chats (id, kind, title) VALUES (%s, %s, %s) RETURNING *",
            (new_id(), kind, make_title(title)),
        )
        return cur.fetchone()


def add_message(chat_id: str, role: str, text: str, meta: dict | None = None,
                audio_name: str | None = None, image_name: str | None = None,
                message_id: str | None = None) -> dict:
    with db.cursor(dict_rows=True) as cur:
        cur.execute(
            """
            INSERT INTO messages (id, chat_id, role, text, audio_name, image_name, meta)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (message_id or new_id(), chat_id, role, text, audio_name, image_name,
             json.dumps(meta or {}, ensure_ascii=False)),
        )
        row = cur.fetchone()
        cur.execute("UPDATE chats SET updated_at = now() WHERE id = %s", (chat_id,))
        return row


def set_title_from_question(chat_id: str, question: str) -> str | None:
    """Ставит заголовок из первого вопроса, если сейчас там заглушка."""
    with db.cursor(dict_rows=True) as cur:
        cur.execute("SELECT title FROM chats WHERE id = %s", (chat_id,))
        row = cur.fetchone()
        if row is None:
            return None
        if row["title"] in PLACEHOLDER_TITLES and question.strip():
            title = make_title(question)
            cur.execute("UPDATE chats SET title = %s WHERE id = %s", (title, chat_id))
            return title
        return row["title"]


def _save_upload(chat_id: str, message_id: str, upload: UploadFile) -> str:
    data = upload.file.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        raise HTTPException(400, "Пустой файл")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Файл слишком большой")

    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in MEDIA_TYPES:
        guessed = {v: k for k, v in MEDIA_TYPES.items()}
        suffix = guessed.get((upload.content_type or "").split(";")[0], ".bin")

    folder = chat_dir(chat_id)
    name = f"{message_id}{suffix}"
    path = (folder / name).resolve()
    if folder.resolve().parent != config.DATA_DIR.resolve() or path.parent != folder.resolve():
        raise HTTPException(400, "Некорректный путь медиафайла")
    folder.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return name


# --- HTTP --------------------------------------------------------------------

@router.get("/chats")
def list_chats(kind: str = Query("text")):
    if kind not in LISTED_KINDS:
        raise HTTPException(400, f"Список доступен только для: {', '.join(LISTED_KINDS)}")
    with db.cursor(dict_rows=True) as cur:
        cur.execute("SELECT * FROM chats WHERE kind = %s ORDER BY updated_at DESC", (kind,))
        return [serialize_chat(r) for r in cur.fetchall()]


@router.post("/chats")
def post_chat(body: dict):
    return serialize_chat(create_chat(body.get("kind", "text"), body.get("title", "")))


@router.get("/chats/{chat_id}")
def read_chat(chat_id: str):
    chat = get_chat(chat_id)
    if chat is None:
        raise HTTPException(404, "Чат не найден")
    with db.cursor(dict_rows=True) as cur:
        cur.execute("SELECT * FROM messages WHERE chat_id = %s ORDER BY created_at, id",
                    (chat_id,))
        messages = [serialize_message(r) for r in cur.fetchall()]
    return {**serialize_chat(chat), "messages": messages}


@router.delete("/chats/{chat_id}")
def delete_chat(chat_id: str):
    chat = get_chat(chat_id)
    if chat is None:
        raise HTTPException(404, "Чат не найден")
    if chat["kind"] == "avatar":
        raise HTTPException(400, "Чат аватара удалить нельзя")
    with db.cursor() as cur:
        cur.execute("DELETE FROM chats WHERE id = %s", (chat_id,))
    shutil.rmtree(chat_dir(chat_id), ignore_errors=True)
    return {"ok": True}


@router.post("/chats/{chat_id}/messages")
def post_message(chat_id: str,
                 role: str = Form(...),
                 text: str = Form(""),
                 meta: str = Form("{}"),
                 audio: UploadFile | None = File(None),
                 image: UploadFile | None = File(None)):
    if get_chat(chat_id) is None:
        raise HTTPException(404, "Чат не найден")
    if role not in ("user", "assistant"):
        raise HTTPException(400, "role должен быть user или assistant")
    try:
        meta_dict = json.loads(meta or "{}")
    except json.JSONDecodeError:
        raise HTTPException(400, "meta должен быть JSON-объектом")
    if not isinstance(meta_dict, dict):
        raise HTTPException(400, "meta должен быть JSON-объектом")

    message_id = new_id()
    audio_name = _save_upload(chat_id, message_id, audio) if audio else None
    image_name = _save_upload(chat_id, message_id, image) if image else None
    row = add_message(chat_id, role, text, meta_dict, audio_name, image_name, message_id)
    if role == "user":
        set_title_from_question(chat_id, text)
    return serialize_message(row)


@router.post("/chats/{chat_id}/messages/{message_id}/audio")
def attach_audio(chat_id: str, message_id: str, audio: UploadFile = File(...)):
    with db.cursor(dict_rows=True) as cur:
        cur.execute("SELECT * FROM messages WHERE id = %s AND chat_id = %s FOR UPDATE",
                    (message_id, chat_id))
        if cur.fetchone() is None:
            raise HTTPException(404, "Сообщение не найдено")
        name = _save_upload(chat_id, message_id, audio)
        cur.execute(
            "UPDATE messages SET audio_name = %s WHERE id = %s AND chat_id = %s RETURNING *",
            (name, message_id, chat_id),
        )
        row = cur.fetchone()
    if row is None:
        raise HTTPException(404, "Сообщение не найдено")
    return serialize_message(row)


class MessageNote(BaseModel):
    note: str = Field(max_length=1000)


@router.patch("/chats/{chat_id}/messages/{message_id}/note")
def update_note(chat_id: str, message_id: str, body: MessageNote):
    with db.cursor(dict_rows=True) as cur:
        cur.execute(
            "UPDATE messages SET meta = meta || %s::jsonb "
            "WHERE id = %s AND chat_id = %s RETURNING *",
            (json.dumps({"note": body.note}, ensure_ascii=False), message_id, chat_id),
        )
        row = cur.fetchone()
    if row is None:
        raise HTTPException(404, "Сообщение не найдено")
    return serialize_message(row)


@router.get("/media/{chat_id}/{message_id}/{kind}")
def media(chat_id: str, message_id: str, kind: str):
    if kind not in ("audio", "image", "video"):
        raise HTTPException(404, "Нет такого типа медиа")
    with db.cursor(dict_rows=True) as cur:
        cur.execute("SELECT * FROM messages WHERE id = %s AND chat_id = %s",
                    (message_id, chat_id))
        row = cur.fetchone()
    if row is None:
        raise HTTPException(404, "Сообщение не найдено")

    name = {"audio": row["audio_name"], "image": row["image_name"],
            "video": (row["meta"] or {}).get("video")}[kind]
    if not name:
        raise HTTPException(404, "Файла нет")

    # Защита от выхода за пределы data/ через подставленные имена
    data_root = config.DATA_DIR.resolve()
    path = (chat_dir(chat_id) / name).resolve()
    if data_root not in path.parents or not path.is_file():
        raise HTTPException(404, "Файла нет")

    return FileResponse(path, media_type=MEDIA_TYPES.get(path.suffix.lower(),
                                                         "application/octet-stream"))
