"""
Шлюз — единственная точка входа для фронтенда.

Запуск из папки backend:
    uvicorn server:app --host 127.0.0.1 --port 8080
Если фронтенд собран (frontend/dist), интерфейс открывается на том же порту.
"""

import asyncio
import shutil
import time
from typing import Literal
from contextlib import asynccontextmanager

import requests
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import chats
import config
import db
import ollama_client
import rag
import speech
import vision
import xray
import avatar_jobs

TMP_DIR = config.DATA_DIR / "tmp"
TMP_MAX_AGE = 24 * 3600


def log(message: str) -> None:
    print(f"[шлюз] {message}", flush=True)


def cleanup_tmp() -> None:
    """Удаляет рабочие папки старше суток: упавшие задачи оставляют мусор."""
    if not TMP_DIR.is_dir():
        return
    now = time.time()
    for item in TMP_DIR.iterdir():
        if now - item.stat().st_mtime <= TMP_MAX_AGE:
            continue
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink(missing_ok=True)


async def _hourly_cleanup() -> None:
    while True:
        await asyncio.sleep(3600)
        cleanup_tmp()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    cleanup_tmp()
    try:
        db.init_schema()
        avatar_jobs.init_jobs()
        log(f"база готова, фрагментов в базе знаний: {db.count_chunks()}")
    except Exception as error:   # шлюз поднимается и без базы, health это покажет
        log(f"база недоступна: {error}")
    log(f"модель: {config.CHAT_MODEL}, эмбеддинги: {config.EMBED_MODEL}")
    task = asyncio.create_task(_hourly_cleanup())
    yield
    task.cancel()


app = FastAPI(title="Локальный ассистент", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                   allow_headers=["*"])
app.include_router(chats.router)
app.include_router(speech.router)
app.include_router(vision.router)
app.include_router(xray.classifier_router("pneumonia", config.PNEUMONIA_MODEL_PATH))
app.include_router(xray.classifier_router("tuberculosis", config.TUBERCULOSIS_MODEL_PATH))
app.include_router(avatar_jobs.router)


@app.exception_handler(db.DatabaseUnavailable)
async def database_unavailable(_request, error):
    return JSONResponse(status_code=503, content={"detail": str(error)})


# --- health ------------------------------------------------------------------

def _model_present(wanted: str, available: list[str]) -> bool:
    if ":" not in wanted:
        wanted += ":latest"
    return wanted in available


def _check_service(url: str) -> bool | None:
    """None — компонент не подключён. Таймаут считаем признаком живого
    сервиса: занятый инференсом процесс может не успеть ответить."""
    if not url:
        return None
    try:
        session = requests.Session()
        session.trust_env = False
        return session.get(url, timeout=3).ok
    except requests.Timeout:
        return True
    except requests.RequestException:
        return False


@app.get("/api/health")
def health():
    result = {
        "ok": False,
        "ollama": False,
        "db": False,
        "chunks": 0,
        "model": config.CHAT_MODEL,
        "embedModel": config.EMBED_MODEL,
        "missingModels": [],
        "whisper": _check_service(f"{config.WHISPER_URL}/v1/models" if config.WHISPER_URL else ""),
        "tts": _check_service(f"{config.TTS_URL}/health" if config.TTS_URL else ""),
        "yolo": config.YOLO_MODEL_PATH.is_file() if config.VISION_ENABLED else None,
    }

    try:
        models = ollama_client.list_models()
        result["ollama"] = True
        result["missingModels"] = [m for m in (config.CHAT_MODEL, config.EMBED_MODEL)
                                   if not _model_present(m, models)]
    except requests.Timeout:
        result["ollama"] = True          # занята генерацией, но жива
    except requests.RequestException:
        pass

    try:
        result["chunks"] = db.count_chunks()
        result["db"] = True
    except Exception:
        pass

    optional = [result[k] for k in ("whisper", "tts", "yolo") if result[k] is not None]
    result["ok"] = (result["ollama"] and result["db"] and result["chunks"] > 0
                    and not result["missingModels"] and all(optional))
    return result


# --- текстовый чат ------------------------------------------------------------

class ChatRequest(BaseModel):
    message: str
    chatId: str | None = None
    userMessageId: str | None = None
    mode: Literal["rag", "model"] = "rag"


@app.post("/api/chat")
def chat(body: ChatRequest):
    question = body.message.strip()
    if not question:
        raise HTTPException(400, "Пустой вопрос")
    if len(question) > config.MAX_QUESTION_CHARS:
        raise HTTPException(400, f"Вопрос длиннее {config.MAX_QUESTION_CHARS} символов")

    user_message = None
    chat_title = None
    if body.userMessageId and not body.chatId:
        raise HTTPException(400, "Для сохранённого сообщения нужен chatId")
    if body.chatId:
        if chats.get_chat(body.chatId) is None:
            raise HTTPException(404, "Чат не найден")
        # Вопрос сохраняем сразу: он не должен пропасть, даже если модель упадёт
        if body.userMessageId:
            saved = chats.get_message(body.chatId, body.userMessageId)
            if saved is None:
                raise HTTPException(404, "Сообщение не найдено в этом чате")
            if saved["role"] != "user" or saved["text"] != question:
                raise HTTPException(400, "Сохранённое сообщение не совпадает с вопросом")
            user_message = chats.serialize_message(saved)
        else:
            user_message = chats.serialize_message(chats.add_message(body.chatId, "user", question))
        chat_title = chats.set_title_from_question(body.chatId, question)

    try:
        if body.mode == "rag":
            result = rag.rag_answer(question)
        else:
            started = time.perf_counter()
            answer = rag.clean_answer(ollama_client.chat(
                "Ты — полезный собеседник. Отвечай по-русски, кратко, без markdown. "
                "Используй свои знания. Если не знаешь ответа, скажи об этом.", question))
            if not answer:
                raise HTTPException(502, "Модель вернула пустой ответ. Попробуйте ещё раз")
            elapsed = round(time.perf_counter() - started, 2)
            result = {"answer": answer, "sources": [], "refused": False,
                      "timings": {"retrieve": 0, "llm": elapsed, "total": elapsed}}
        result["mode"] = body.mode
    except ollama_client.OllamaUnavailable as error:
        raise HTTPException(503, str(error))
    log(f"вопрос «{question[:60]}» → {result['timings']['total']} с"
        f"{', отказ' if result['refused'] else ''}")

    assistant_message = None
    if body.chatId:
        assistant_message = chats.serialize_message(chats.add_message(
            body.chatId, "assistant", result["answer"],
            meta={"sources": result["sources"], "refused": result["refused"],
                  "timings": result["timings"], "mode": body.mode},
        ))

    return {**result, "userMessage": user_message, "assistantMessage": assistant_message,
            "chatTitle": chat_title}


# --- фронтенд ----------------------------------------------------------------

if (config.FRONTEND_DIST / "index.html").is_file():
    app.mount("/", StaticFiles(directory=config.FRONTEND_DIST, html=True), name="frontend")
else:
    @app.get("/", response_class=HTMLResponse)
    def frontend_missing():
        return ("<meta charset='utf-8'><body style='font-family:sans-serif;padding:40px'>"
                "<h2>Шлюз работает, но фронтенд не собран</h2>"
                "<p>Выполните <code>npm install</code> и <code>npm run build</code> "
                "в папке <code>frontend</code> или запустите <code>start.bat</code>.</p>"
                "<p>Проверка API: <a href='/api/health'>/api/health</a></p></body>")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=config.GATEWAY_HOST, port=config.GATEWAY_PORT)
