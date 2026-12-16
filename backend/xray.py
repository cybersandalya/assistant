"""Локальная учебная классификация рентгеновских снимков."""

import io
import json
import logging
import math
from base64 import b64encode
from functools import lru_cache

import numpy as np
import onnxruntime as ort
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError

import config

MAX_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 24_000_000
logger = logging.getLogger(__name__)


@lru_cache(maxsize=2)
def load_model(path, condition):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(
        str(path), sess_options=options, providers=["CPUExecutionProvider"]
    )
    metadata = json.loads(session.get_modelmeta().custom_metadata_map[condition])
    size = metadata["imageSize"]
    inputs = session.get_inputs()
    outputs = session.get_outputs()
    if (
        len(inputs) != 1
        or inputs[0].name != "xray"
        or inputs[0].shape != [1, 1, size, size]
        or len(outputs) != 1
        or outputs[0].name != f"{condition}_score"
        or not 0 < metadata["threshold"] < 1
    ):
        raise ValueError("Несовместимый формат ONNX-модели")
    return session, metadata


def available_model(path, condition):
    if not path.is_file():
        raise HTTPException(503, "Файл учебной модели не найден на сервере.")
    try:
        return load_model(path, condition)
    except Exception as error:
        logger.exception("Не удалось загрузить модель %s", condition)
        raise HTTPException(503, "Не удалось загрузить учебную модель.") from error


def prepare_image(data: bytes, size: int):
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG"]) as source:
            if source.width * source.height > MAX_PIXELS:
                raise HTTPException(413, "Разрешение снимка превышает 24 мегапикселя.")
            if getattr(source, "n_frames", 1) != 1:
                raise HTTPException(400, "Загрузите один снимок без анимации.")
            image = ImageOps.exif_transpose(source)
            if image.mode in {"I", "I;16", "I;16B", "I;16L"}:
                values = np.asarray(image, dtype=np.float32)
                low, high = float(values.min()), float(values.max())
                if low == high:
                    raise HTTPException(400, "На снимке нет перепада яркости.")
                image = Image.fromarray(((values - low) / (high - low) * 255).astype(np.uint8))
            else:
                image = image.convert("L")
            side = min(image.size)
            image = ImageOps.fit(image, (side, side))
            image = image.resize((size, size), Image.Resampling.BICUBIC)
            if image.getextrema()[0] == image.getextrema()[1]:
                raise HTTPException(400, "На снимке нет перепада яркости.")
            return (np.asarray(image, dtype=np.float32) / 255.0)[None, None]
    except Image.DecompressionBombError as error:
        raise HTTPException(413, "Слишком большое разрешение снимка.") from error
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as error:
        raise HTTPException(400, "Не удалось прочитать снимок. Загрузите файл JPEG или PNG.") from error


def model_score(session, condition, inputs):
    try:
        (output,) = session.run([f"{condition}_score"], {"xray": inputs})
        score = float(output.item())
        if not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError("Некорректная оценка модели")
        return score
    except Exception as error:
        logger.exception("Ошибка классификации снимка (%s)", condition)
        raise HTTPException(503, "Модель не смогла обработать снимок.") from error


def occlusion_heatmap(inputs, score_image, base_score, positive_class):
    image = inputs[0, 0]
    size = image.shape[0]
    patch = max(1, size // 4)
    starts = np.linspace(0, size - patch, 7).astype(int)
    influence = np.zeros_like(image)
    coverage = np.zeros_like(image)
    baseline = float(image.mean())
    direction = 1 if positive_class else -1
    for y in starts:
        for x in starts:
            area = np.s_[y:y + patch, x:x + patch]
            masked = inputs.copy()
            masked[0, 0][area] = baseline
            drop = direction * (base_score - score_image(masked))
            influence[area] += drop
            coverage[area] += 1

    heat = np.maximum(0, influence / coverage)
    peak = float(heat.max())
    preview_size = (256, 256)
    gray = Image.fromarray(np.rint(image * 255).astype(np.uint8))
    background = gray.resize(preview_size, Image.Resampling.BICUBIC).convert("RGB")
    has_highlights = peak > 1e-6
    if has_highlights:
        intensity = Image.fromarray(heat / peak).resize(preview_size, Image.Resampling.BILINEAR)
        relative = np.asarray(intensity)
        palette = np.stack((np.full_like(relative, 255), 220 - 175 * relative, 45 - 25 * relative), axis=-1)
        color = Image.fromarray(palette.astype(np.uint8))
        opacity = Image.fromarray(np.rint(relative * 184).astype(np.uint8))
        background = Image.composite(color, background, opacity)
    encoded = io.BytesIO()
    background.save(encoded, format="PNG")
    return b64encode(encoded.getvalue()).decode("ascii"), has_highlights


def classifier_router(condition, model_path):
    router = APIRouter(prefix=f"/api/{condition}", tags=[condition])

    @router.get("/model")
    def model_details():
        _, metadata = available_model(model_path, condition)
        return metadata

    @router.get("/examples/{label}")
    def example(label: str):
        if label not in {"normal", condition}:
            raise HTTPException(404, "Пример не найден.")
        path = config.BACKEND / "models" / f"{condition}-examples" / f"{label}.png"
        if not path.is_file():
            raise HTTPException(404, "Пример не найден.")
        return FileResponse(path, media_type="image/png")

    def prepare_upload(file):
        data = file.file.read(MAX_BYTES + 1)
        if not data:
            raise HTTPException(400, "Файл пуст.")
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "Файл превышает 15 МБ.")
        session, metadata = available_model(model_path, condition)
        inputs = prepare_image(data, metadata["imageSize"])
        return session, inputs, metadata["threshold"]

    @router.post("/predict")
    def predict(file: UploadFile = File(...)):
        session, inputs, threshold = prepare_upload(file)
        score = model_score(session, condition, inputs)
        return {
            "label": condition if score >= threshold else "normal",
            "scores": {"normal": 1 - score, condition: score},
            "threshold": threshold,
        }

    @router.post("/heatmap")
    def heatmap(file: UploadFile = File(...)):
        session, inputs, threshold = prepare_upload(file)

        def score_image(tensor):
            return model_score(session, condition, tensor)

        score = score_image(inputs)
        positive = score >= threshold
        image, has_highlights = occlusion_heatmap(inputs, score_image, score, positive)
        return {
            "image": f"data:image/png;base64,{image}",
            "label": condition if positive else "normal",
            "hasHighlights": has_highlights,
        }

    return router
