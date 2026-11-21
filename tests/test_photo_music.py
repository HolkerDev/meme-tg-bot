import json
import subprocess
from pathlib import Path

import pytest
from pytest import MonkeyPatch

from meme_nova.platforms._photo_music import render_photo_with_music


def write_inputs(
    tmp_path: Path, start: object = 29000, duration: object = 72000
) -> tuple[Path, Path]:
    photo, audio = tmp_path / "image.webp", tmp_path / "track_audio.mp4"
    photo.write_bytes(b"photo")
    audio.write_bytes(b"audio")
    audio.with_suffix(".mp4.json").write_text(
        json.dumps({"bot_audio_start_ms": start, "bot_audio_duration_ms": duration})
    )
    return photo, audio


@pytest.mark.parametrize("start", [0, 29000, 29000.5])
def test_render_uses_selected_excerpt(
    monkeypatch: MonkeyPatch, tmp_path: Path, start: float
) -> None:
    photo, audio = write_inputs(tmp_path, start)

    def fake_run(
        cmd: list[str], *, check: bool, capture_output: bool, timeout: int
    ) -> subprocess.CompletedProcess[bytes]:
        assert cmd[cmd.index("-ss") + 1] == str(start / 1000)
        assert cmd[cmd.index("-t") + 1] == "72.0"
        assert cmd.index("-ss") > cmd.index(str(photo))
        assert cmd.index("-ss") < cmd.index(str(audio))
        Path(cmd[-1]).write_bytes(b"video")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert render_photo_with_music(photo, audio, 100) == b"video"


@pytest.mark.parametrize(
    ("start", "duration"),
    [
        (None, 72000),
        (29000, None),
        (-1, 1000),
        (0, 0),
        (0, 600001),
        (True, 1000),
        ("29000", 72000),
        (float("nan"), 1000),
        (0, float("inf")),
    ],
)
def test_invalid_timing_keeps_photo(
    monkeypatch: MonkeyPatch, tmp_path: Path, start: object, duration: object
) -> None:
    photo, audio = write_inputs(tmp_path, start, duration)

    def unexpected_run(*args: object, **kwargs: object) -> None:
        pytest.fail("Missing or invalid timing must not start FFmpeg")

    monkeypatch.setattr(subprocess, "run", unexpected_run)
    assert render_photo_with_music(photo, audio, 100) is None


@pytest.mark.parametrize("failure", ["missing", "timeout", "encoding", "oversize", "empty"])
def test_conversion_failure_keeps_photo(
    monkeypatch: MonkeyPatch, tmp_path: Path, failure: str
) -> None:
    photo, audio = write_inputs(tmp_path)

    def fake_run(
        cmd: list[str], *, check: bool, capture_output: bool, timeout: int
    ) -> subprocess.CompletedProcess[bytes]:
        if failure == "missing":
            raise FileNotFoundError("ffmpeg")
        if failure == "timeout":
            raise subprocess.TimeoutExpired(cmd, timeout)
        Path(cmd[-1]).write_bytes(b"x" * 101 if failure == "oversize" else b"")
        return subprocess.CompletedProcess(cmd, 1 if failure == "encoding" else 0, b"", b"error")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert render_photo_with_music(photo, audio, 100) is None
