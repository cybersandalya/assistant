"""
Ядро RAG: поиск фрагментов в pgvector и ответ модели по ним.

Устройство перенесено из второй лабораторной вместе с её выводами:
- мягкий системный промпт без дословной фразы отказа (жёсткий провоцировал
  ложные отказы: 11 из 15 при корректном контексте);
- отказ на вопросах вне базы обеспечивает порог по расстоянию до ближайшего
  фрагмента, а не модель — тогда она не галлюцинирует и не тратит время.
"""

import re
import time

import config
import db
import ollama_client

SYSTEM_PROMPT = (
    "Ты — ассистент, который отвечает на вопросы по приведённым фрагментам "
    "учебных материалов. Прочитай фрагменты и ответь на вопрос по-русски, "
    "в одном–трёх коротких предложениях, без списков и разметки. "
    "Сразу называй суть. Опирайся только на фрагменты и ничего не добавляй "
    "от себя. Отказывайся отвечать только в том случае, если во фрагментах "
    "действительно нет нужных сведений."
)

# Фразы, по которым видно, что модель сама отказалась отвечать
_REFUSAL_MARKERS = (
    "ответа нет", "нет ответа", "не содерж", "отсутству", "нет информации",
    "нет сведений", "не указан", "не говорится", "не упомина", "этого нет",
)


def vector_literal(embedding: list[float]) -> str:
    return "[" + ",".join(map(str, embedding)) + "]"


def retrieve_context(question: str, k: int = config.TOP_K) -> list[dict]:
    """K ближайших фрагментов по косинусному расстоянию (оператор <=>)."""
    vec = vector_literal(ollama_client.embed(question))
    with db.cursor() as cur:
        cur.execute(
            f"""
            SELECT title, chunk_number, content, embedding <=> %s::vector AS distance
            FROM {config.KB_TABLE}
            ORDER BY distance
            LIMIT %s
            """,
            (vec, k),
        )
        return [
            {"title": t, "chunk": n, "content": c, "distance": float(d)}
            for t, n, c, d in cur.fetchall()
        ]


def build_prompt(question: str, rows: list[dict]) -> str:
    blocks = [f"[Фрагмент {i}]\n{r['content']}" for i, r in enumerate(rows, start=1)]
    return f"Вопрос:\n{question}\n\nФрагменты:\n\n" + "\n\n".join(blocks)


def clean_answer(text: str) -> str:
    """Убирает блок размышлений и markdown: ответ потом может пойти в озвучку."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\*\*|__|\*|`", "", text)          # жирный, курсив, код
    text = re.sub(r"^\s*(#{1,6}|>)\s*", "", text, flags=re.M)   # заголовки, цитаты
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    text = re.sub(r"^\s*\d+[.)]\s+", "", text, flags=re.M)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def is_refusal(text: str) -> bool:
    low = text.lower()
    return any(marker in low for marker in _REFUSAL_MARKERS)


def rag_answer(question: str, k: int = config.TOP_K) -> dict:
    """
    Возвращает:
      answer   — текст ответа;
      sources  — [{title, chunk, distance}] фрагменты, по которым отвечала модель;
      refused  — True, если ответа в базе нет;
      timings  — {retrieve, llm, total} в секундах.
    """
    started = time.perf_counter()
    rows = retrieve_context(question, k)
    retrieve_time = time.perf_counter() - started

    best = rows[0]["distance"] if rows else None
    if best is None or best > config.DISTANCE_THRESHOLD:
        return {
            "answer": config.NO_ANSWER_TEXT,
            "sources": [],
            "refused": True,
            "bestDistance": best,
            "timings": {"retrieve": round(retrieve_time, 2), "llm": 0.0,
                        "total": round(time.perf_counter() - started, 2)},
        }

    llm_started = time.perf_counter()
    raw = ollama_client.chat(SYSTEM_PROMPT, build_prompt(question, rows))
    llm_time = time.perf_counter() - llm_started

    answer = clean_answer(raw) or config.NO_ANSWER_TEXT
    refused = is_refusal(answer)

    return {
        "answer": answer,
        "sources": [] if refused else [
            {"title": r["title"], "chunk": r["chunk"], "distance": round(r["distance"], 4)}
            for r in rows
        ],
        "refused": refused,
        "bestDistance": best,
        "timings": {"retrieve": round(retrieve_time, 2), "llm": round(llm_time, 2),
                    "total": round(time.perf_counter() - started, 2)},
    }


if __name__ == "__main__":
    import sys

    q = " ".join(sys.argv[1:]) or "Что такое переобучение модели?"
    result = rag_answer(q)
    print("Вопрос:", q)
    print("Ответ:", result["answer"])
    for s in result["sources"]:
        print(f"  {s['title']} #{s['chunk']}  distance={s['distance']}")
    print("Время:", result["timings"])
