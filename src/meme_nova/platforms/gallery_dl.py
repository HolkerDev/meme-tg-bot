import logging
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from ._photo_music import render_photo_with_music
from .base import TELEGRAM_BOT_UPLOAD_LIMIT_BYTES, host_matches

logger = logging.getLogger(__name__)

PHOTO_EXTS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif"})
VIDEO_EXTS = frozenset({".mp4", ".mov", ".webm", ".mkv", ".avi"})
GALLERY_DL_TIMEOUT_SECONDS = 60


def _natural_path_key(path: Path) -> tuple[tuple[int, int | str], ...]:
    return tuple(
        (1, int(part)) if part.isdecimal() else (0, part.casefold())
        for part in re.split(r"(\d+)", path.as_posix())
    )


def download_media(
    url: str,
    max_filesize: int = TELEGRAM_BOT_UPLOAD_LIMIT_BYTES,
    cookies_file: str | None = None,
) -> list[tuple[bytes, bool]]:
    with tempfile.TemporaryDirectory() as tmpdir:
        cmd = [sys.executable, "-m", "gallery_dl", "--quiet", "--dest", tmpdir]
        is_instagram = host_matches(url, ("instagram.com", "instagr.am"))
        if is_instagram:
            cmd[2] = "meme_nova.platforms._instagram_gallery"
            cmd += [
                "--filename",
                "{num}_{media_id}{bot_audio:?//}.{extension}",
                "--write-metadata",
                "-o",
                "extractor.instagram.audio=true",
            ]
        if cookies_file:
            cmd += ["--cookies", cookies_file]
        cmd.append(url)
        try:
            result = subprocess.run(
                cmd,
                check=False,
                capture_output=True,
                timeout=GALLERY_DL_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            logger.warning("gallery-dl timeout url=%s", url)
            return []
        except Exception:
            logger.exception("gallery-dl invocation failed url=%s", url)
            return []
        if result.returncode != 0:
            logger.info(
                "gallery-dl rc=%s url=%s stderr=%s",
                result.returncode,
                url,
                result.stderr.decode(errors="replace")[:500],
            )
        media: list[tuple[bytes, bool]] = []
        paths = sorted(Path(tmpdir).rglob("*"), key=_natural_path_key if is_instagram else None)
        audio_paths = [
            p for p in paths if is_instagram and p.is_file() and p.stem.endswith("_audio")
        ]
        visual_paths = [
            p
            for p in paths
            if p.is_file() and p not in audio_paths and p.suffix.lower() in PHOTO_EXTS | VIDEO_EXTS
        ]
        # A carousel has no fixed slide timing. Preserve its original media/order.
        music = None
        if (
            is_instagram
            and len(visual_paths) == 1
            and len(audio_paths) == 1
            and visual_paths[0].suffix.lower() in PHOTO_EXTS
            and 0 < audio_paths[0].stat().st_size <= max_filesize
            and visual_paths[0].stat().st_size <= max_filesize
        ):
            music = render_photo_with_music(visual_paths[0], audio_paths[0], max_filesize)
        if music is not None:
            return [(music, True)]
        for path in visual_paths:
            if path.stat().st_size > max_filesize:
                logger.info("gallery-dl file too large, skipping: %s", path.name)
                continue
            media.append((path.read_bytes(), path.suffix.lower() in VIDEO_EXTS))
        return media
