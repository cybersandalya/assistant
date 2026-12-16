"""Prepare bounded media and run Wav2Lip without blocking the request thread."""
import os
import re
import subprocess
import threading
import math
import time
import wave
from pathlib import Path

import config


def clip_path(name):
    names = {"neutral": "neutral.mp4", "thinking": "thinking.mp4", "photo": "avatar.png"}
    if name not in names:
        raise ValueError("Неизвестное лицо аватара")
    path = config.AVATAR_DIR / names[name]
    if name == "photo" and not path.is_file():
        path = config.AVATAR_DIR / "avatar.jpg"
    return path


def readiness(face):
    required = [config.WAV2LIP_PYTHON, config.WAV2LIP_CHECKPOINT,
                config.WAV2LIP_DIR / "checkpoints" / "mobilenet.pth"]
    if not all(path.is_file() for path in required):
        return "Wav2Lip не подготовлен. Запустите setup-avatar.ps1."
    if not clip_path(face).is_file():
        return "Нет выбранного лица. Добавьте фото или видео в папку avatar."
    return None


def ffmpeg(*args):
    try:
        subprocess.run([config.FFMPEG_BIN, "-nostdin", "-y", "-v", "error", *map(str, args)],
                       check=True, capture_output=True, timeout=120)
    except FileNotFoundError as exc:
        raise RuntimeError("Не найден ffmpeg. Проверьте FFMPEG_BIN.") from exc
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("Не удалось подготовить аудио или лицо аватара через ffmpeg.") from exc


def _render_window(wav, face, folder, on_progress, timeout):
    short = folder / "short.wav"
    ffmpeg("-i", wav, "-af", "apad=whole_dur=0.4", "-t", config.AVATAR_MAX_SECONDS, "-ac", 1, "-ar", 24000, short)
    try:
        result = subprocess.run([config.FFPROBE_BIN, "-v", "error", "-show_entries",
                                 "format=duration", "-of", "default=nw=1:nk=1", str(short)],
                                check=True, capture_output=True, text=True, timeout=30)
        duration = float(result.stdout.strip())
        if not 0 < duration <= config.AVATAR_MAX_SECONDS + .1:
            raise ValueError("duration")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Не удалось измерить аудио. Проверьте ffprobe и FFPROBE_BIN.") from exc
    source = clip_path(face)
    prepared = folder / ("face.jpg" if face == "photo" else "face.mp4")
    if face == "photo":
        ffmpeg("-i", source, "-vf", "scale=-2:720", "-frames:v", 1, "-q:v", 3, prepared)
    else:
        ffmpeg("-stream_loop", -1, "-i", source, "-t", duration + .4,
               "-vf", "scale=-2:480", "-an", "-r", 25, "-c:v", "libx264",
               "-preset", "veryfast", "-crf", 20, "-pix_fmt", "yuv420p", prepared)
    output = folder / "result.mp4"
    command = [str(config.WAV2LIP_PYTHON), "-u", str(config.BACKEND / "wav2lip_cpu.py"),
               "--checkpoint_path", str(config.WAV2LIP_CHECKPOINT), "--face", str(prepared),
               "--audio", str(short), "--outfile", str(output), "--wav2lip_batch_size",
               str(config.WAV2LIP_BATCH), "--out_height", str(config.WAV2LIP_HEIGHT)]
    env = {**os.environ, "PYTHONUTF8": "1"}
    timed_out = threading.Event()
    with subprocess.Popen(command, cwd=config.WAV2LIP_DIR, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                          creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0) as process:
        def expire():
            timed_out.set()
            process.kill()
        timer = threading.Timer(timeout, expire)
        timer.start()
        try:
            with (folder / "wav2lip.log").open("w", encoding="utf-8") as log:
                for line in process.stdout:
                    log.write(line)
                    log.flush()
                    match = re.search(r"AVATARPROG window (\d+)/(\d+)", line)
                    total = re.search(r"AVATARPROG windows (\d+)", line)
                    if match:
                        on_progress(int(match[1]), int(match[2]))
                    elif total:
                        on_progress(0, int(total[1]))
            code = process.wait()
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()
                process.wait()
    if timed_out.is_set():
        raise RuntimeError("Синхронизация губ превысила время ожидания.")
    if code or not output.is_file() or output.stat().st_size < 100:
        raise RuntimeError("Wav2Lip не создал видео. Проверьте лицо анфас и журнал задачи.")
    # Browser-compatible codecs regardless of upstream ffmpeg defaults.
    browser_output = folder / "browser.mp4"
    # Wav2Lip loses a few frames at the mel boundary. Pad each window back to
    # its exact audio duration so concatenating windows cannot drift from speech.
    ffmpeg("-i", output, "-vf", f"tpad=stop_mode=clone:stop_duration=1,trim=duration={duration}",
           "-r", 25, "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", browser_output)
    return browser_output


def render(wav, face, folder, on_progress):
    """Bound each inference window, but preserve the entire answer in one MP4."""
    if config.AVATAR_MAX_SECONDS < 1:
        raise RuntimeError("AVATAR_MAX_SECONDS должен быть не меньше секунды")
    normalized = folder / "full.wav"
    ffmpeg("-i", wav, "-ac", 1, "-ar", 24000, "-c:a", "pcm_s16le", normalized)
    deadline = time.monotonic() + config.AVATAR_SYNC_TIMEOUT
    parts = []
    with wave.open(str(normalized), "rb") as audio:
        full_duration = audio.getnframes() / audio.getframerate()
        # Whole video frames avoid accumulated timestamp rounding at joins.
        window_frames = max(25, int(config.AVATAR_MAX_SECONDS * 25))
        frames_per_window = window_frames * 960  # 24000 Hz / 25 fps
        total = math.ceil(audio.getnframes() / frames_per_window)
        if not total:
            raise RuntimeError("Пустая озвучка аватара")
        on_progress(0, total)
        for index in range(total):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("Синхронизация губ превысила время ожидания.")
            part_dir = folder / f"part-{index:04d}"
            part_dir.mkdir()
            chunk = part_dir / "input.wav"
            with wave.open(str(chunk), "wb") as target:
                target.setparams(audio.getparams())
                target.writeframes(audio.readframes(frames_per_window))
            parts.append(_render_window(chunk, face, part_dir, lambda *_: None, remaining))
            on_progress(index + 1, total)
    playlist = folder / "parts.txt"
    playlist.write_text("".join(f"file '{part.relative_to(folder).as_posix()}'\n" for part in parts), encoding="utf-8")
    output = folder / "browser.mp4"
    # Audio is muxed once from the complete waveform, never cut at lip-sync joins.
    ffmpeg("-f", "concat", "-safe", 0, "-i", playlist, "-i", normalized,
           "-map", "0:v:0", "-map", "1:a:0", "-vf",
           f"tpad=stop_mode=clone:stop_duration=1,trim=duration={full_duration},setpts=PTS-STARTPTS",
           "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac",
           "-movflags", "+faststart", output)
    return output
