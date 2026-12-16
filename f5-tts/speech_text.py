"""Подготовка текста и выбор образца без зависимостей от ML-библиотек."""

import re
from pathlib import Path


def clean_text(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", " ", text, flags=re.S | re.I)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"!?(?:\[([^\]]*)\])\([^)]*\)", r"\1", text)
    text = re.sub(r"^\s*(?:#{1,6}|>|[-•]|\d+[.)])\s+", "", text, flags=re.M)
    return " ".join(re.sub(r"[*_`~]", "", text).split())


def text_chunks(text: str, limit: int) -> list[str]:
    if limit < 1:
        raise ValueError("TTS_CHUNK_CHARS должен быть положительным")
    chunks, current = [], ""
    for sentence in re.split(r"(?<=[.!?;])\s+", text):
        # Очень длинное предложение/слово тоже разбиваем, ничего не теряя.
        for word in sentence.split():
            pieces = [word[i:i + limit] for i in range(0, len(word), limit)]
            for piece in pieces:
                candidate = (current + " " + piece).strip()
                if len(candidate) > limit:
                    chunks.append(current)
                    current = piece
                else:
                    current = candidate
    if current:
        chunks.append(current)
    return chunks


def voice_files(folder: Path) -> dict[str, Path]:
    return {wav.stem: wav for wav in sorted(folder.glob("*.wav"))
            if wav.with_suffix(".txt").is_file()}


def choose_voice(requested: str, voices: dict[str, Path]) -> Path:
    if not voices:
        raise ValueError("Нет образцов голоса. Добавьте WAV и TXT в f5-tts/voices")
    if requested in voices:
        return voices[requested]
    if requested in ("ru", "en", "alloy") and "voice" in voices:
        return voices["voice"]
    for name in ("voice", "ru", "en"):
        if name in voices:
            return voices[name]
    return next(iter(voices.values()))
