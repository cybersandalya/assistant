"""
Индексация базы знаний: нарезка .txt-файлов на чанки, эмбеддинги, запись в pgvector.

Запуск:
    python indexer.py                 переиндексировать всё с параметрами из config
    python indexer.py 400 200         задать chunk_size и overlap
    python indexer.py --if-empty      индексировать, только если база пуста

Переиндексация стирает все фрагменты из таблицы базы знаний и пишет их заново.
"""

import sys
import time
from pathlib import Path

import config
import db
import ollama_client
from rag import vector_literal


def chunk_text(text: str, chunk_size: int, overlap: int):
    """Нарезка по словам с перекрытием. Отдаёт пары (номер, текст)."""
    if overlap >= chunk_size:
        raise ValueError("overlap должен быть меньше chunk_size")

    words = text.replace("\n", " ").split()
    start, number = 0, 0
    while start < len(words):
        end = min(start + chunk_size, len(words))
        chunk = " ".join(words[start:end])
        if chunk.strip():
            yield number, chunk
            number += 1
        if end == len(words):
            break
        start = end - overlap


def index_knowledge(folder: Path = config.KNOWLEDGE_DIR,
                    chunk_size: int = config.CHUNK_SIZE,
                    overlap: int = config.CHUNK_OVERLAP) -> int:
    files = sorted(folder.glob("*.txt"))
    if not files:
        raise FileNotFoundError(f"В папке {folder} нет файлов .txt")

    db.init_schema()
    plan = [(f, list(chunk_text(f.read_text(encoding="utf-8-sig"), chunk_size, overlap)))
            for f in files]
    total = sum(len(chunks) for _, chunks in plan)

    print(f"Документов: {len(files)}, фрагментов: {total} "
          f"(chunk_size={chunk_size}, overlap={overlap})", flush=True)

    started = time.perf_counter()
    done = 0
    with db.cursor() as cur:
        cur.execute(f"TRUNCATE {config.KB_TABLE} RESTART IDENTITY")
        for path, chunks in plan:
            for number, chunk in chunks:
                cur.execute(
                    f"INSERT INTO {config.KB_TABLE} (title, content, chunk_number, embedding) "
                    f"VALUES (%s, %s, %s, %s::vector)",
                    (path.name, chunk, number, vector_literal(ollama_client.embed(chunk))),
                )
                done += 1
                print(f"  [{done}/{total}] {path.name} #{number}", flush=True)

    print(f"Готово за {time.perf_counter() - started:.0f} с", flush=True)
    return total


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    chunk_size = int(args[0]) if len(args) > 0 else config.CHUNK_SIZE
    overlap = int(args[1]) if len(args) > 1 else config.CHUNK_OVERLAP

    if "--if-empty" in sys.argv:
        db.init_schema()
        existing = db.count_chunks()
        if existing:
            print(f"База знаний уже проиндексирована: {existing} фрагментов", flush=True)
            return

    index_knowledge(chunk_size=chunk_size, overlap=overlap)


if __name__ == "__main__":
    main()
