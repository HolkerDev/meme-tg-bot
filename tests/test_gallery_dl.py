import subprocess
from pathlib import Path

import pytest
from pytest import MonkeyPatch

from meme_nova.platforms import gallery_dl


def test_gallery_images_follow_numeric_filename_order(monkeypatch: MonkeyPatch) -> None:
    def fake_run(
        cmd: list[str], *, check: bool, capture_output: bool, timeout: int
    ) -> subprocess.CompletedProcess[bytes]:
        destination = Path(cmd[cmd.index("--dest") + 1])
        assert cmd[cmd.index("--filename") + 1] == "{num}_{media_id}{bot_audio:?//}.{extension}"
        for number, media_id in ((10, 500), (2, 900), (1, 700), (11, 100), (3, 800)):
            (destination / f"{number}_{media_id}.jpg").write_bytes(str(number).encode())
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert gallery_dl.download_media("https://www.instagram.com/p/example/") == [
        (str(number).encode(), False) for number in (1, 2, 3, 10, 11)
    ]


@pytest.mark.parametrize("rendered", [b"video with music", None])
def test_instagram_music_video_or_original_photo(
    monkeypatch: MonkeyPatch, rendered: bytes | None
) -> None:
    def fake_run(
        cmd: list[str], *, check: bool, capture_output: bool, timeout: int
    ) -> subprocess.CompletedProcess[bytes]:
        assert cmd[2] == "meme_nova.platforms._instagram_gallery"
        assert "--write-metadata" in cmd
        assert "extractor.instagram.audio=true" in cmd
        destination = Path(cmd[cmd.index("--dest") + 1])
        (destination / "1_image.webp").write_bytes(b"photo")
        (destination / "1_track_audio.mp4").write_bytes(b"audio only")
        (destination / "1_track_audio.mp4.json").write_text("{}")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    def render(photo: Path, audio: Path, max_filesize: int) -> bytes | None:
        assert photo.read_bytes() == b"photo"
        assert audio.read_bytes() == b"audio only"
        return rendered

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(gallery_dl, "render_photo_with_music", render)
    assert gallery_dl.download_media("https://www.instagram.com/p/example/") == [
        (rendered, True) if rendered else (b"photo", False)
    ]


@pytest.mark.parametrize("video", [False, True])
def test_instagram_carousel_and_existing_video_exclude_separate_audio(
    monkeypatch: MonkeyPatch, video: bool
) -> None:
    def fake_run(
        cmd: list[str], *, check: bool, capture_output: bool, timeout: int
    ) -> subprocess.CompletedProcess[bytes]:
        destination = Path(cmd[cmd.index("--dest") + 1])
        (destination / ("1_image.mp4" if video else "1_image.jpg")).write_bytes(b"first")
        if not video:
            (destination / "2_image.jpg").write_bytes(b"second")
        (destination / "2_track_audio.mp4").write_bytes(b"audio only")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    def unexpected_render(*args: object) -> None:
        pytest.fail("Carousels and existing videos must not be converted")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(gallery_dl, "render_photo_with_music", unexpected_render)
    expected = [(b"first", video)] if video else [(b"first", False), (b"second", False)]
    assert gallery_dl.download_media("https://www.instagram.com/p/example/") == expected


def test_other_platform_keeps_original_downloader(monkeypatch: MonkeyPatch) -> None:
    def fake_run(
        cmd: list[str], *, check: bool, capture_output: bool, timeout: int
    ) -> subprocess.CompletedProcess[bytes]:
        assert cmd[2] == "gallery_dl"
        assert "--write-metadata" not in cmd
        destination = Path(cmd[cmd.index("--dest") + 1])
        (destination / "original_audio.mp4").write_bytes(b"video")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert gallery_dl.download_media("https://www.pinterest.com/pin/example/") == [(b"video", True)]
