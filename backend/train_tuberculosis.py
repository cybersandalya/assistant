"""Обучение и оценка на снимках Shenzhen Hospital CXR и Montgomery County CXR."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from torch import nn

from config import BACKEND, DATA_DIR, TUBERCULOSIS_MODEL_PATH
from train_pneumonia import SEED, build_model, evaluate, export, fit, loader

SIZE = 96


class NormalizeContrast(nn.Module):
    def forward(self, image):
        centered = image - image.mean(dim=(-2, -1), keepdim=True)
        scale = (centered.square().mean(dim=(-2, -1), keepdim=True) + 1e-4).sqrt()
        return (centered / scale).clamp(-3, 3)


def splits_from_dataset(path):
    rng = np.random.default_rng(SEED)
    parts = {split: [] for split in ("train", "val", "test")}
    test_names = []
    with np.load(path, allow_pickle=False) as data:
        for source in ("shenzhen", "montgomery"):
            images = data[f"{source}_images"]
            labels = data[f"{source}_labels"]
            names = data[f"{source}_filenames"]
            for label in (0, 1):
                indices = rng.permutation(np.flatnonzero(labels == label))
                holdout = round(len(indices) * 0.15)
                test, val, train = np.split(indices, [holdout, 2 * holdout])
                for split, subset in (("train", train), ("val", val), ("test", test)):
                    parts[split].append((images[subset], labels[subset]))
                test_names.extend(names[test])
    splits = {}
    for split, subsets in parts.items():
        images, labels = zip(*subsets)
        splits[split] = np.concatenate(images), np.concatenate(labels)
    return splits, np.array(test_names)


def augment(inputs):
    count = len(inputs)
    angles = (torch.rand(count) - 0.5) * 0.14
    scale = 0.95 + 0.1 * torch.rand(count)
    cosine, sine = angles.cos() * scale, angles.sin() * scale
    flip = torch.where(torch.rand(count) < 0.5, -1.0, 1.0)
    x, y = ((torch.rand(2, count) - 0.5) * 0.10)
    transforms = torch.stack((cosine * flip, -sine, x, sine * flip, cosine, y), dim=1)
    grid = F.affine_grid(transforms.reshape(count, 2, 3), inputs.shape, align_corners=False)
    images = F.grid_sample(inputs, grid, padding_mode="border", align_corners=False)
    contrast = 0.85 + 0.3 * torch.rand(count, 1, 1, 1)
    brightness = (torch.rand(count, 1, 1, 1) - 0.5) * 0.12
    return (images * contrast + brightness).clamp(0, 1)


@torch.no_grad()
def write_examples(model, test, test_names):
    images, labels = test
    scores = np.concatenate([model(inputs).sigmoid().numpy().ravel() for inputs, _ in loader(test)])
    folder = BACKEND / "models" / "tuberculosis-examples"
    folder.mkdir(parents=True, exist_ok=True)
    for label, name in ((0, "normal"), (1, "tuberculosis")):
        examples = np.flatnonzero((labels == label) & ((scores >= 0.5) == label))
        if not len(examples):
            raise ValueError(f"No correctly classified test sample for {name}")
        index = int(examples[0])
        Image.fromarray(images[index]).save(folder / f"{name}.png")
        print(f"{name}: {test_names[index]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATA_DIR / "tuberculosis_nlm_96.npz")
    parser.add_argument("--output", type=Path, default=TUBERCULOSIS_MODEL_PATH)
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--write-examples", action="store_true")
    args = parser.parse_args()
    if args.epochs < 1 or args.threads < 1:
        parser.error("--epochs и --threads должны быть положительными")

    torch.manual_seed(SEED)
    torch.set_num_threads(args.threads)
    splits, test_names = splits_from_dataset(args.dataset)
    model = nn.Sequential(NormalizeContrast(), build_model(SIZE))
    best_epoch = fit(model, loader(splits["train"], shuffle=True), loader(splits["val"]), args.epochs, augment)
    metadata = {
        "name": "CNN · Shenzhen и Montgomery CXR",
        "imageSize": SIZE,
        "threshold": 0.5,
        "seed": SEED,
        "epochs": args.epochs,
        "selectedEpoch": best_epoch,
        "splitSizes": {split: len(labels) for split, (_, labels) in splits.items()},
        "test": evaluate(model, loader(splits["test"])),
    }
    export(model, args.output, metadata, "tuberculosis")
    print(json.dumps(metadata, indent=2, ensure_ascii=False))
    if args.write_examples:
        write_examples(model, splits["test"], test_names)


if __name__ == "__main__":
    main()
