"""Одноразовая загрузка весов и открытого демонстрационного образца голоса.

Запускается из whisper/.venv; не требует torch. Существующий voice.wav не заменяет.
"""

import os
import sys
from pathlib import Path
from urllib.request import urlopen

# Обычный HTTP предсказуемее Xet на Windows и в сетях с прокси.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
from huggingface_hub import hf_hub_download, snapshot_download

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import config


def main():
    print("[подготовка] Whisper base", flush=True)
    snapshot_download("Systran/faster-whisper-base", local_dir=str(config.WHISPER_MODEL_PATH))
    print("[подготовка] русский F5-TTS и словарь", flush=True)
    repo = "Misha24-10/F5-TTS_RUSSIAN"
    target = config.TTS_CKPT_FILE
    if not target.is_file():
        source = Path(hf_hub_download(repo, "F5TTS_v1_Base/model_240000_inference.safetensors"))
        target.parent.mkdir(parents=True, exist_ok=True)
        # Копирование даёт переносимый локальный путь, не ссылку на HF-кеш.
        import shutil
        shutil.copyfile(source, target)
    vocab = Path(config.TTS_VOCAB_FILE)
    if not vocab.is_file():
        import shutil
        source = hf_hub_download(repo, "F5TTS_v1_Base/vocab.txt")
        vocab.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, vocab)
    voices = config.TTS_VOICES_DIR
    voices.mkdir(parents=True, exist_ok=True)
    russian = voices / "ruslan.wav"
    if not russian.is_file():
        url = "https://misha24-10.github.io/Misha24-10/audios/promts/base/000010_RUSLAN.wav"
        with urlopen(url, timeout=120) as response:
            russian.write_bytes(response.read())
        russian.with_suffix(".txt").write_text(
            "Я дважды был женат, и оба раза счастливо.", encoding="utf-8")
    print("[подготовка] готово. Вокодер загрузится при первом старте TTS.", flush=True)


if __name__ == "__main__":
    main()
