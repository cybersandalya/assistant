"""Подключение к PostgreSQL и идемпотентное создание схемы."""

from contextlib import contextmanager

import psycopg2
import psycopg2.extras

import config


class DatabaseUnavailable(RuntimeError):
    """База не отвечает или недоступна с заданными учётными данными."""


def connect():
    try:
        return psycopg2.connect(
            host=config.DB_HOST,
            port=config.DB_PORT,
            dbname=config.DB_NAME,
            user=config.DB_USER,
            password=config.DB_PASSWORD,
            connect_timeout=5,
        )
    except psycopg2.OperationalError as error:
        raise DatabaseUnavailable(
            f"PostgreSQL недоступен ({config.DB_HOST}:{config.DB_PORT}). "
            f"Запустите контейнер: docker start {config.DB_CONTAINER}"
        ) from error


@contextmanager
def cursor(dict_rows: bool = False):
    """Курсор в транзакции: commit при успехе, rollback при ошибке."""
    conn = connect()
    try:
        factory = psycopg2.extras.RealDictCursor if dict_rows else None
        with conn.cursor(cursor_factory=factory) as cur:
            yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema() -> None:
    """Создаёт таблицы, если их ещё нет. Можно вызывать сколько угодно раз."""
    with cursor() as cur:
        cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        if cur.fetchone() is None:
            # Создать расширение может только владелец базы или суперпользователь.
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")

        # База знаний. Индекс не создаём намеренно: на тысячах фрагментов
        # точный перебор быстрый, а ANN-индексы на малых выборках
        # пропускают ближайшие фрагменты.
        cur.execute(f"""
            CREATE TABLE IF NOT EXISTS {config.KB_TABLE} (
                id           SERIAL PRIMARY KEY,
                title        TEXT NOT NULL,
                content      TEXT NOT NULL,
                chunk_number INTEGER NOT NULL,
                embedding    VECTOR({config.EMBED_DIM})
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS chats (
                id         TEXT PRIMARY KEY,
                kind       TEXT NOT NULL,
                title      TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        # Чат аватара в системе ровно один.
        cur.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS chats_one_avatar
                ON chats (kind) WHERE kind = 'avatar'
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id         TEXT PRIMARY KEY,
                chat_id    TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
                role       TEXT NOT NULL,
                text       TEXT NOT NULL DEFAULT '',
                audio_name TEXT,
                image_name TEXT,
                meta       JSONB NOT NULL DEFAULT '{}',
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        cur.execute("""
            CREATE INDEX IF NOT EXISTS messages_chat_created
                ON messages (chat_id, created_at)
        """)


def count_chunks() -> int:
    with cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {config.KB_TABLE}")
        return cur.fetchone()[0]
