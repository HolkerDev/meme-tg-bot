import json
import logging
import math
import subprocess
from pathlib import Path

from .base import DEFAULT_MAX_DURATION_SECONDS

logger = logging.getLogger(__name__)
PHOTO_MUSIC_TIMEOUT_SECONDS = 180


def render_photo_with_music(photo: Path, audio: Path, max_filesize: int) -> bytes | None:
    """Render the selected excerpt; any failure leaves the original photo usable."""
    output = photo.with_name(f"{photo.stem}_music.mp4")
    try:
        metadata = json.loads(audio.with_suffix(audio.suffix + ".json").read_text())
        start_ms = metadata.get("bot_audio_start_ms")
        duration_ms = metadata.get("bot_audio_duration_ms")
        if (
            type(start_ms) not in (int, float)
            or type(duration_ms) not in (int, float)
            or not math.isfinite(start_ms)
            or not math.isfinite(duration_ms)
            or start_ms < 0
            or not 0 < duration_ms <= DEFAULT_MAX_DURATION_SECONDS * 1000
        ):
            logger.info("Instagram music has no usable excerpt timing")
            return None
        result = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-y",
                "-v",
                "error",
                "-loop",
                "1",
                "-framerate",
                "1",
                "-i",
                str(photo),
                "-ss",
                str(start_ms / 1000),
                "-i",
                str(audio),
                "-t",
                str(duration_ms / 1000),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-vf",
                "scale=w='min(720,iw)':h='min(720,ih)':"
                "force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuv420p",
                "-c:v",
                "libx264",
                "-tune",
                "stillimage",
                "-preset",
                "veryfast",
                "-r",
                "24",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-shortest",
                "-movflags",
                "+faststart",
                str(output),
            ],
            check=False,
            capture_output=True,
            timeout=PHOTO_MUSIC_TIMEOUT_SECONDS,
        )
        if result.returncode != 0:
            logger.warning(
                "Instagram music conversion failed: %s",
                result.stderr.decode(errors="replace")[:500],
            )
            return None
        if output.is_file() and 0 < output.stat().st_size <= max_filesize:
            return output.read_bytes()
        logger.info("Instagram music video is empty or exceeds the upload limit")
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        logger.warning("Instagram music conversion unavailable", exc_info=True)
    return None
