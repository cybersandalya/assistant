"""
Клиент Ollama: эмбеддинги и чат.

Все вызовы идут через сессию с trust_env = False: иначе переменные
HTTP_PROXY из окружения молча уводят запросы к localhost в прокси.
"""

import time

import requests

import config

_session = requests.Session()
_session.trust_env = False

RETRY_DELAYS = (5, 10)   # пауза перед второй и третьей попыткой, секунды


class OllamaUnavailable(RuntimeError):
    """Ollama не отвечает или вернула ошибку."""


def _post(path: str, payload: dict, timeout: int) -> requests.Response:
    """POST с тремя попытками на сетевых ошибках и ответах 5xx."""
    url = f"{config.OLLAMA_URL}{path}"
    last_error = None

    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            response = _session.post(url, json=payload, timeout=timeout)
            if response.status_code < 500:
                return response
            last_error = f"HTTP {response.status_code}: {response.text[:200]}"
        except (requests.ConnectionError, requests.Timeout) as error:
            last_error = str(error)

        if attempt < len(RETRY_DELAYS):
            time.sleep(RETRY_DELAYS[attempt])

    # Технические подробности — в лог шлюза, пользователю — понятный текст
    print(f"[ollama] {path}: {last_error}", flush=True)
    raise OllamaUnavailable(
        "Ollama не отвечает. Запустите контейнер: docker start ollama"
    )


def embed(text: str) -> list[float]:
    """Вектор текста. /api/embed — актуальный эндпоинт,
    /api/embeddings — запасной для старых версий Ollama."""
    response = _post(
        "/api/embed",
        {"model": config.EMBED_MODEL, "input": text, "keep_alive": config.KEEP_ALIVE},
        config.EMBED_TIMEOUT,
    )
    if response.status_code == 404:
        response = _post(
            "/api/embeddings",
            {"model": config.EMBED_MODEL, "prompt": text, "keep_alive": config.KEEP_ALIVE},
            config.EMBED_TIMEOUT,
        )
        _raise_for_status(response)
        return response.json()["embedding"]

    _raise_for_status(response)
    return response.json()["embeddings"][0]


def chat(system: str, user: str) -> str:
    response = _post(
        "/api/chat",
        {
            "model": config.CHAT_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "think": False,                 # qwen3.5 иначе долго «размышляет»
            "keep_alive": config.KEEP_ALIVE,
            "options": {
                "num_ctx": config.NUM_CTX,
                "num_predict": config.NUM_PREDICT,
                "temperature": config.TEMPERATURE,
            },
        },
        config.CHAT_TIMEOUT,
    )
    _raise_for_status(response)
    return response.json()["message"]["content"]


def list_models(timeout: float = 3) -> list[str]:
    response = _session.get(f"{config.OLLAMA_URL}/api/tags", timeout=timeout)
    response.raise_for_status()
    return [m["name"] for m in response.json().get("models", [])]


def _raise_for_status(response: requests.Response) -> None:
    if response.status_code == 404 and "model" in response.text.lower():
        raise OllamaUnavailable(
            f"Модель не найдена в Ollama. Скачайте её: "
            f"docker exec ollama ollama pull {config.CHAT_MODEL}"
        )
    if response.status_code >= 400:
        print(f"[ollama] HTTP {response.status_code}: {response.text[:300]}", flush=True)
        raise OllamaUnavailable(f"Ollama вернула ошибку {response.status_code}, "
                                f"подробности в окне шлюза")
