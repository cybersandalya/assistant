import json
import math
import shutil
import struct
import subprocess
import wave

import pytest

import avatar_render
import config


def test_full_audio_is_muxed_across_multiple_lipsync_windows(tmp_path, monkeypatch):
    if not shutil.which(config.FFMPEG_BIN) or not shutil.which(config.FFPROBE_BIN):
        pytest.skip('ffmpeg and ffprobe required')
    monkeypatch.setattr(config, 'AVATAR_MAX_SECONDS', 2)
    source = tmp_path / 'answer.wav'
    rate, seconds = 24000, 5.3
    with wave.open(str(source), 'wb') as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(rate)
        out.writeframes(b''.join(struct.pack('<h', int(8000*math.sin(2*math.pi*440*i/rate))) for i in range(int(rate*seconds))))
    lengths = []
    def window(wav, face, folder, progress, timeout):
        with wave.open(str(wav), 'rb') as audio:
            duration = audio.getnframes()/audio.getframerate()
        lengths.append(duration)
        out = folder / 'browser.mp4'
        avatar_render.ffmpeg('-f','lavfi','-i',f'color=c=blue:s=64x64:r=25:d={duration}',
                             '-an','-c:v','libx264','-pix_fmt','yuv420p',out)
        return out
    monkeypatch.setattr(avatar_render, '_render_window', window)
    progress = []
    result = avatar_render.render(source, 'photo', tmp_path, lambda a,b: progress.append((a,b)))
    data = json.loads(subprocess.check_output([config.FFPROBE_BIN,'-v','error','-show_streams','-of','json',str(result)]))
    streams = {stream['codec_type']: stream for stream in data['streams']}
    assert set(streams) == {'audio','video'}
    assert float(streams['audio']['duration']) == pytest.approx(seconds, abs=.08)
    assert float(streams['video']['duration']) == pytest.approx(seconds, abs=.08)
    assert lengths == pytest.approx([2, 2, 1.3])
    assert progress == [(0,3),(1,3),(2,3),(3,3)]
