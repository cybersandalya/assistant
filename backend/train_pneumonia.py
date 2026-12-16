"""Обучение CNN на PneumoniaMNIST 64 и экспорт для ONNX Runtime."""

import argparse
import hashlib
import json
import urllib.request
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import torch
from PIL import Image
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from config import BACKEND, DATA_DIR, PNEUMONIA_MODEL_PATH

DATASET_URL = "https://zenodo.org/records/10519652/files/pneumoniamnist_64.npz?download=1"
DATASET_MD5 = "8f4eceb4ccffa70c672198ea285246c6"
SEED = 42


def load_dataset(path: Path):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(DATASET_URL, timeout=60) as response:
            data = response.read()
        if hashlib.md5(data).hexdigest() != DATASET_MD5:
            raise ValueError("Контрольная сумма загруженного архива не совпала")
        path.write_bytes(data)
    if hashlib.md5(path.read_bytes()).hexdigest() != DATASET_MD5:
        raise ValueError(f"Контрольная сумма архива {path} не совпала")
    with np.load(path, allow_pickle=False) as archive:
        return {
            split: (archive[f"{split}_images"], archive[f"{split}_labels"].ravel())
            for split in ("train", "val", "test")
        }


def loader(split, *, shuffle=False):
    images, labels = split
    inputs = torch.from_numpy(images[:, None].astype(np.float32) / 255.0)
    targets = torch.from_numpy(labels.astype(np.float32))
    return DataLoader(TensorDataset(inputs, targets), batch_size=64, shuffle=shuffle)


def build_model(image_size=64):
    layers = []
    for in_channels, out_channels in ((1, 16), (16, 32), (32, 48)):
        layers.extend([
            nn.Conv2d(in_channels, out_channels, 3, padding=1),
            nn.BatchNorm2d(out_channels),
            nn.ReLU(),
            nn.MaxPool2d(2),
        ])
    return nn.Sequential(
        *layers, nn.AvgPool2d(image_size // 32), nn.Flatten(), nn.Dropout(0.25), nn.Linear(48 * 4 * 4, 1)
    )


@torch.no_grad()
def evaluate(model, batches):
    model.eval()
    scores = np.concatenate([model(inputs).sigmoid().numpy().ravel() for inputs, _ in batches])
    labels = batches.dataset.tensors[1].numpy().astype(bool)
    predicted = scores >= 0.5
    tp = int(np.count_nonzero(predicted & labels))
    tn = int(np.count_nonzero(~predicted & ~labels))
    fp = int(np.count_nonzero(predicted & ~labels))
    fn = int(np.count_nonzero(~predicted & labels))
    positive = scores[labels]
    negative = scores[~labels]
    auc = np.mean(positive[:, None] > negative) + 0.5 * np.mean(positive[:, None] == negative)
    return {
        "samples": len(labels),
        "accuracy": (tp + tn) / len(labels),
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "recall": tp / (tp + fn),
        "specificity": tn / (tn + fp),
        "f1": 2 * tp / (2 * tp + fp + fn),
        "auc": float(auc),
        "confusion": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
    }


def export(model, path, metadata, condition="pneumonia"):
    import onnx

    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".onnx", delete=False) as temp:
        temp_path = Path(temp.name)
    try:
        size = metadata["imageSize"]
        torch.onnx.export(
            nn.Sequential(model, nn.Sigmoid()).eval(),
            torch.zeros((1, 1, size, size)),
            str(temp_path),
            input_names=["xray"],
            output_names=[f"{condition}_score"],
            opset_version=17,
            dynamo=False,
        )
        artifact = onnx.load(temp_path)
        onnx.helper.set_model_props(artifact, {condition: json.dumps(metadata)})
        onnx.checker.check_model(artifact)
        onnx.save(artifact, temp_path)
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def fit(model, train, validation, epochs, transform=None):
    loss_fn = nn.BCEWithLogitsLoss()
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001)
    best_score = -1
    for epoch in range(1, epochs + 1):
        model.train()
        for inputs, labels in train:
            if transform is not None:
                inputs = transform(inputs)
            optimizer.zero_grad()
            loss = loss_fn(model(inputs).squeeze(1), labels)
            loss.backward()
            optimizer.step()
        metrics = evaluate(model, validation)
        score = (metrics["recall"] + metrics["specificity"]) / 2
        print(f"Epoch {epoch:2}/{epochs} | validation balanced accuracy {score:.4f}", flush=True)
        if score > best_score:
            best_score = score
            best_epoch = epoch
            best_weights = {name: tensor.clone() for name, tensor in model.state_dict().items()}

    model.load_state_dict(best_weights)
    return best_epoch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATA_DIR / "pneumoniamnist_64.npz")
    parser.add_argument("--output", type=Path, default=PNEUMONIA_MODEL_PATH)
    parser.add_argument("--epochs", type=int, default=15)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--write-examples", action="store_true")
    args = parser.parse_args()
    if args.epochs < 1 or args.threads < 1:
        parser.error("--epochs и --threads должны быть положительными")

    torch.manual_seed(SEED)
    torch.set_num_threads(args.threads)
    splits = load_dataset(args.dataset)
    train = loader(splits["train"], shuffle=True)
    validation = loader(splits["val"])
    model = build_model()
    best_epoch = fit(model, train, validation, args.epochs)
    metadata = {
        "name": "CNN · PneumoniaMNIST",
        "imageSize": 64,
        "threshold": 0.5,
        "seed": SEED,
        "epochs": args.epochs,
        "selectedEpoch": best_epoch,
        "splitSizes": {split: len(labels) for split, (_, labels) in splits.items()},
        "test": evaluate(model, loader(splits["test"])),
    }
    export(model, args.output, metadata)
    print(json.dumps(metadata, indent=2, ensure_ascii=False))

    if args.write_examples:
        folder = BACKEND / "models" / "pneumonia-examples"
        folder.mkdir(parents=True, exist_ok=True)
        images, _ = splits["test"]
        for index, name in ((3, "normal"), (0, "pneumonia")):
            Image.fromarray(images[index]).save(folder / f"{name}.png")
            print(f"{name}: test[{index}]")


if __name__ == "__main__":
    main()
