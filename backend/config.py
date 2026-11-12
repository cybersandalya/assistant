"""
Единственное место, где живут настройки проекта.

Значения берутся из переменных окружения или из файла .env в корне
репозитория, а если их нет — из дефолтов ниже. Остальные модули
импортируют константы отсюда и ничего не дублируют у себя.
"""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"


def _load_env_file(path: Path) -> None:
    """Минимальный разбор .env: KEY=VALUE, комментарии через #.
    Переменные, уже заданные в окружении, не перезаписываются."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_env_file(ROOT / ".env")


def _str(name: str, default: str) -> str:
    return os.getenv(name, default)


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, default))


def _float(name: str, default: float) -> float:
    return float(os.getenv(name, default))


def _path(name: str, default: Path) -> Path:
    value = os.getenv(name)
    if not value:
        return default
    p = Path(value)
    return p if p.is_absolute() else (ROOT / p)


# --- PostgreSQL + pgvector -------------------------------------------------
DB_HOST = _str("DB_HOST", "localhost")
DB_PORT = _int("DB_PORT", 5432)
DB_NAME = _str("DB_NAME", "ragdb")
DB_USER = _str("DB_USER", "raguser")
DB_PASSWORD = _str("DB_PASSWORD", "password")

# Отдельная таблица, чтобы не затирать таблицу documents из лабораторных:
# её может понадобиться показать на защите.
KB_TABLE = _str("KB_TABLE", "kb_documents")

# --- Ollama ----------------------------------------------------------------
OLLAMA_URL = _str("OLLAMA_URL", "http://localhost:11434").rstrip("/")
CHAT_MODEL = _str("CHAT_MODEL", "qwen3.5:2b")
EMBED_MODEL = _str("EMBED_MODEL", "nomic-embed-text")
EMBED_DIM = _int("EMBED_DIM", 768)          # должно совпадать с моделью эмбеддингов
KEEP_ALIVE = _str("KEEP_ALIVE", "30m")

# --- RAG -------------------------------------------------------------------
# Параметры выбраны по результатам второй лабораторной.
KNOWLEDGE_DIR = _path("KNOWLEDGE_DIR", ROOT / "knowledge")
CHUNK_SIZE = _int("CHUNK_SIZE", 400)
CHUNK_OVERLAP = _int("CHUNK_OVERLAP", 200)
TOP_K = _int("TOP_K", 5)

# Если ближайший фрагмент дальше этого косинусного расстояния, считаем,
# что ответа в базе нет, и модель не вызываем. Порог подобран для
# nomic-embed-text и нарезки 400/200 — при смене модели или нарезки
# его нужно пересчитать (см. README).
DISTANCE_THRESHOLD = _float("DISTANCE_THRESHOLD", 0.276)

NUM_CTX = _int("NUM_CTX", 8192)
NUM_PREDICT = _int("NUM_PREDICT", 160)
TEMPERATURE = _float("TEMPERATURE", 0.3)

NO_ANSWER_TEXT = _str("NO_ANSWER_TEXT", "В базе знаний этого нет.")
MAX_QUESTION_CHARS = _int("MAX_QUESTION_CHARS", 2000)

# --- Сервисы следующих этапов (пока выключены) -----------------------------
# Пустая строка значит «компонент не подключён»: health его не проверяет.
WHISPER_URL = _str("WHISPER_URL", "").rstrip("/")
TTS_URL = _str("TTS_URL", "").rstrip("/")
YOLO_MODEL_PATH = _path("YOLO_MODEL_PATH", BACKEND / "models" / "yolo11n.onnx")
VISION_ENABLED = _str("VISION_ENABLED", "0") == "1"

# --- Шлюз ------------------------------------------------------------------
GATEWAY_HOST = _str("GATEWAY_HOST", "127.0.0.1")
GATEWAY_PORT = _int("GATEWAY_PORT", 8080)
DATA_DIR = _path("DATA_DIR", BACKEND / "data")
FRONTEND_DIST = _path("FRONTEND_DIST", ROOT / "frontend" / "dist")

# Таймауты сетевых вызовов, секунды
EMBED_TIMEOUT = _int("EMBED_TIMEOUT", 300)
CHAT_TIMEOUT = _int("CHAT_TIMEOUT", 900)
