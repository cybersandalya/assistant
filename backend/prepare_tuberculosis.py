"""Подготовить PNG из открытых коллекций NLM к обучению на 96 × 96."""

import concurrent.futures
import re
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import requests

from config import DATA_DIR
from xray import prepare_image

BASE = "https://data.lhncbc.nlm.nih.gov/public/Tuberculosis-Chest-X-ray-Datasets"
SOURCES = {
    "shenzhen": ("Shenzhen-Hospital-CXR-Set/CXR_png", 662),
    "montgomery": ("Montgomery-County-CXR-Set/MontgomerySet/CXR_png", 138),
}
SIZE = 96
FILENAME = re.compile(r"(?:CHN|MCU)CXR_\d+_([01])\.png")


def fetch(url):
    for attempt in range(3):
        try:
            response = requests.get(url, timeout=(10, 60))
            response.raise_for_status()
            return response
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(attempt + 1)


def save_array(path, save):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with temporary.open("wb") as stream:
            save(stream)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def download_source(directory, expected, cache):
    base = f"{BASE}/{directory}"
    files = sorted(
        name for item in fetch(f"{base}/index.json").json()["Contents"]
        if FILENAME.fullmatch(name := item["Key"])
    )
    if len(files) != expected:
        raise ValueError(f"{directory}: ожидалось {expected} изображений, получено {len(files)}")
    cache.mkdir(parents=True, exist_ok=True)

    def prepare(name):
        path = cache / f"{name}.npy"
        if path.is_file():
            return np.load(path, allow_pickle=False)
        tensor = prepare_image(fetch(f"{base}/{name}").content, SIZE)
        image = np.rint(tensor[0, 0] * 255).astype(np.uint8)
        save_array(path, lambda stream: np.save(stream, image))
        return image

    images = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        for image in pool.map(prepare, files):
            images.append(image)
            if len(images) % 50 == 0 or len(images) == expected:
                print(f"{directory}: {len(images)}/{expected}", flush=True)
    labels = [int(FILENAME.fullmatch(name)[1]) for name in files]
    return np.stack(images), np.array(labels, dtype=np.uint8), np.array(files)


def main():
    dataset = {}
    for name, (directory, expected) in SOURCES.items():
        images, labels, filenames = download_source(directory, expected, DATA_DIR / "tuberculosis" / name)
        dataset[f"{name}_images"] = images
        dataset[f"{name}_labels"] = labels
        dataset[f"{name}_filenames"] = filenames
    save_array(DATA_DIR / "tuberculosis_nlm_96.npz", lambda stream: np.savez_compressed(stream, **dataset))


if __name__ == "__main__":
    main()
