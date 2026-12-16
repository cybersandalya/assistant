"""CPU runner for the pinned upstream Wav2Lip; executed in its own venv."""
import os
import sys
from pathlib import Path

import config


def main():
    os.environ["OMP_NUM_THREADS"] = str(config.WAV2LIP_THREADS)
    os.environ["MKL_NUM_THREADS"] = str(config.WAV2LIP_THREADS)
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    # Upstream invokes ffmpeg by name.
    ffmpeg = Path(config.FFMPEG_BIN)
    if ffmpeg.is_absolute():
        os.environ["PATH"] = str(ffmpeg.parent) + os.pathsep + os.environ.get("PATH", "")
    import torch
    torch.set_num_threads(config.WAV2LIP_THREADS)
    torch.set_num_interop_threads(1)
    torch.set_float32_matmul_precision("high")
    sys.path.insert(0, str(config.WAV2LIP_DIR))
    import inference
    inference.device = "cpu"
    inference.face_batch_size = 8
    inference.args = inference.parser.parse_args()
    inference.args.static = Path(inference.args.face).suffix.lower() in (".png", ".jpg", ".jpeg")

    def progress(iterable, total=None, **_kwargs):
        print(f"AVATARPROG windows {total or 0}", flush=True)
        for i, value in enumerate(iterable, 1):
            yield value
            print(f"AVATARPROG window {i}/{total or i}", flush=True)

    inference.tqdm = progress
    Path("temp").mkdir(exist_ok=True)
    inference.do_load(inference.args.checkpoint_path)
    inference.main()


if __name__ == "__main__":
    main()
