"""Run gallery-dl in isolation, preserving Instagram's selected music excerpt.

gallery-dl extracts music URLs but discards music_consumption_info. Keep the
timing in its metadata sidecar and mark audio filenames so audio-only MP4s can
never be mistaken for videos. This hook is confined to the worker process.
"""

from typing import Any

import gallery_dl
from gallery_dl.extractor.instagram import InstagramExtractor


def main() -> None:
    original = InstagramExtractor._extract_audio

    def extract_audio(
        self: Any, src: dict[str, Any], dest: dict[str, Any], info: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        audio: dict[str, Any] | None = original(self, src, dest, info)
        if audio is not None and info:
            consumption = info.get("music_consumption_info") or {}
            muting = consumption.get("audio_muting_info") or {}
            if consumption.get("should_mute_audio") or muting.get("mute_audio"):
                return None
            audio["bot_audio"] = "_audio"
            audio["bot_audio_start_ms"] = consumption.get("audio_asset_start_time_in_ms")
            audio["bot_audio_duration_ms"] = consumption.get("overlap_duration_in_ms")
        return audio

    InstagramExtractor._extract_audio = extract_audio
    raise SystemExit(gallery_dl.main())


if __name__ == "__main__":
    main()
