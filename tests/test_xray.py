from base64 import b64decode
from io import BytesIO

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import xray
from server import app


client = TestClient(app)


@pytest.mark.parametrize(
    ("condition", "label"),
    [
        ("pneumonia", "normal"),
        ("pneumonia", "pneumonia"),
        ("tuberculosis", "normal"),
        ("tuberculosis", "tuberculosis"),
    ],
)
def test_demo_image_runs_through_real_model(condition, label):
    example = client.get(f"/api/{condition}/examples/{label}")
    assert example.status_code == 200
    response = client.post(
        f"/api/{condition}/predict", files={"file": ("sample.png", example.content, "image/png")}
    )
    assert response.status_code == 200
    result = response.json()
    assert result["label"] == label
    assert set(result["scores"]) == {"normal", condition}
    assert sum(result["scores"].values()) == pytest.approx(1)


@pytest.mark.parametrize(("condition", "samples"), [("pneumonia", 624), ("tuberculosis", 120)])
def test_model_reports_complete_test_confusion_matrix(condition, samples):
    response = client.get(f"/api/{condition}/model")
    assert response.status_code == 200
    test = response.json()["test"]
    assert sum(test["confusion"].values()) == test["samples"] == samples


def test_predict_rejects_non_image_with_image_content_type():
    response = client.post(
        "/api/pneumonia/predict", files={"file": ("broken.png", b"not an image", "image/png")}
    )
    assert response.status_code == 400


@pytest.mark.parametrize("condition", ["pneumonia", "tuberculosis"])
def test_heatmap_returns_a_colored_png_for_a_real_positive_example(condition):
    example = client.get(f"/api/{condition}/examples/{condition}")
    response = client.post(
        f"/api/{condition}/heatmap", files={"file": ("sample.png", example.content, "image/png")}
    )
    assert response.status_code == 200
    result = response.json()
    assert result["label"] == condition
    assert result["hasHighlights"]
    prefix, data = result["image"].split(",", 1)
    assert prefix == "data:image/png;base64"
    with Image.open(BytesIO(b64decode(data))) as image:
        assert image.size == (256, 256)
        pixels = np.asarray(image)
        assert (pixels[:, :, 0] > pixels[:, :, 2]).any()


def test_heatmap_explains_the_predicted_negative_class():
    inputs = np.full((1, 1, 64, 64), 0.5, dtype=np.float32)
    inputs[0, 0, 24:40, 24:40] = 0.1

    def positive_score(tensor):
        return float(tensor[0, 0, 32, 32])

    encoded, highlighted = xray.occlusion_heatmap(inputs, positive_score, positive_score(inputs), False)
    assert highlighted
    with Image.open(BytesIO(b64decode(encoded))) as image:
        red, _, blue = image.getpixel((128, 128))
        assert red > blue
        r, g, b = image.getpixel((8, 8))
        assert r == g == b
