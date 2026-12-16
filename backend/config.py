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
DB_CONTAINER = _str("DB_CONTAINER", "pgvector")
OLLAMA_CONTAINER = _str("OLLAMA_CONTAINER", "ollama")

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

# --- Голос: изолированные сервисы -----------------------------------------
# Пустая строка значит «компонент не подключён»: health его не проверяет.
VOICE_ENABLED = _str("VOICE_ENABLED", "1") == "1"
WHISPER_URL = _str("WHISPER_URL", "http://127.0.0.1:9001").rstrip("/") if VOICE_ENABLED else ""
TTS_URL = _str("TTS_URL", "http://127.0.0.1:9002").rstrip("/") if VOICE_ENABLED else ""
WHISPER_MODEL_PATH = _path("WHISPER_MODEL_PATH", ROOT / "whisper" / "faster-whisper-base")
WHISPER_DEVICE = _str("WHISPER_DEVICE", "cpu")
WHISPER_COMPUTE_TYPE = _str("WHISPER_COMPUTE_TYPE", "int8")
WHISPER_LANGUAGE = _str("WHISPER_LANGUAGE", "ru")
WHISPER_PORT = _int("WHISPER_PORT", 9001)
TTS_PORT = _int("TTS_PORT", 9002)
TTS_MODEL = _str("TTS_MODEL", "F5TTS_v1_Base")
TTS_CKPT_FILE = _path("TTS_CKPT_FILE", ROOT / "f5-tts" / "model_last_inference.safetensors")
TTS_VOCAB_FILE = _str("TTS_VOCAB_FILE", "f5-tts/vocab.txt")
if TTS_VOCAB_FILE:
    TTS_VOCAB_FILE = str(_path("TTS_VOCAB_FILE", ROOT / "f5-tts" / "vocab.txt"))
TTS_VOCODER_PATH = _str("TTS_VOCODER_PATH", "")
if TTS_VOCODER_PATH:
    TTS_VOCODER_PATH = str(_path("TTS_VOCODER_PATH", ROOT))
TTS_VOICES_DIR = _path("TTS_VOICES_DIR", ROOT / "f5-tts" / "voices")
TTS_DEVICE = _str("TTS_DEVICE", "cpu")


def _physical_cores() -> int:
    try:
        import psutil
        return psutil.cpu_count(logical=False) or 1
    except ImportError:
        return max(1, (os.cpu_count() or 2) // 2)


TTS_THREADS = _int("TTS_THREADS", _physical_cores())
TTS_NFE_STEP = _int("TTS_NFE_STEP", 32)
TTS_CFG_STRENGTH = _float("TTS_CFG_STRENGTH", 2.0)
TTS_SPEED = _float("TTS_SPEED", 1.0)
TTS_REF_SECONDS = _float("TTS_REF_SECONDS", 6.0)
TTS_CHUNK_CHARS = _int("TTS_CHUNK_CHARS", 180)
TTS_MAX_CHARS = _int("TTS_MAX_CHARS", 10000)
TTS_VOICE = _str("TTS_VOICE", "ruslan")
MAX_AUDIO_BYTES = _int("MAX_AUDIO_BYTES", 25 * 1024 * 1024)
def _ffmpeg_default() -> str:
    import shutil
    if shutil.which("ffmpeg"):
        return "ffmpeg"
    # Переносимый ffmpeg из окружения Whisper, когда системного ещё нет.
    binaries = ROOT / "whisper" / ".venv" / "Lib" / "site-packages" / "imageio_ffmpeg" / "binaries"
    portable = sorted(binaries.glob("ffmpeg*.exe"))
    return str(portable[0]) if portable else "ffmpeg"


FFMPEG_BIN = _str("FFMPEG_BIN", _ffmpeg_default())
TRANSCRIBE_TIMEOUT = _int("TRANSCRIBE_TIMEOUT", 180)

# --- Фото: следующий этап -------------------------------------------------
YOLO_MODEL_PATH = _path("YOLO_MODEL_PATH", BACKEND / "models" / "yolo11n.onnx")
VISION_ENABLED = _str("VISION_ENABLED", "1") == "1"

# --- Курсовая: классификация рентгеновских снимков -------------------------
PNEUMONIA_MODEL_PATH = _path("PNEUMONIA_MODEL_PATH", BACKEND / "models" / "pneumonia_cnn.onnx")
TUBERCULOSIS_MODEL_PATH = _path("TUBERCULOSIS_MODEL_PATH", BACKEND / "models" / "tuberculosis_cnn.onnx")

# --- Шлюз ------------------------------------------------------------------
GATEWAY_HOST = _str("GATEWAY_HOST", "127.0.0.1")
GATEWAY_PORT = _int("GATEWAY_PORT", 8080)
DATA_DIR = _path("DATA_DIR", BACKEND / "data")
FRONTEND_DIST = _path("FRONTEND_DIST", ROOT / "frontend" / "dist")

# Таймауты сетевых вызовов, секунды
EMBED_TIMEOUT = _int("EMBED_TIMEOUT", 300)
CHAT_TIMEOUT = _int("CHAT_TIMEOUT", 900)


# --- Аватар: отдельный процесс Wav2Lip --------------------------------------
AVATAR_DIR = _path("AVATAR_DIR", ROOT / "avatar")
WAV2LIP_DIR = _path("WAV2LIP_DIR", ROOT / "wav2lip")
WAV2LIP_PYTHON = _path("WAV2LIP_PYTHON", WAV2LIP_DIR / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
WAV2LIP_CHECKPOINT = _path("WAV2LIP_CHECKPOINT", WAV2LIP_DIR / "checkpoints" / "wav2lip.pth")
WAV2LIP_THREADS = _int("WAV2LIP_THREADS", _physical_cores())
WAV2LIP_BATCH = _int("WAV2LIP_BATCH", 128)
WAV2LIP_HEIGHT = _int("WAV2LIP_HEIGHT", 480)
AVATAR_MAX_SECONDS = _float("AVATAR_MAX_SECONDS", 6.0)
AVATAR_SYNC_TIMEOUT = _int("AVATAR_SYNC_TIMEOUT", 3600)
FFPROBE_BIN = _str("FFPROBE_BIN", "ffprobe")

if __name__ == "__main__":
    # PowerShell читает те же значения, включая приоритет env над .env.
    import json
    print(json.dumps({name: str(value) if isinstance(value, Path) else value
                      for name, value in globals().copy().items()
                      if name.isupper() and isinstance(value, (str, int, float, Path))}))
