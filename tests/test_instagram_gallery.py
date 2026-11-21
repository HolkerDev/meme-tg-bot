from typing import Any

import gallery_dl
import pytest
from gallery_dl.extractor.instagram import InstagramExtractor
from pytest import MonkeyPatch

from meme_nova.platforms import _instagram_gallery


@pytest.mark.parametrize("muted", [False, True])
def test_worker_preserves_consumption_timing_and_respects_muting(
    monkeypatch: MonkeyPatch, muted: bool
) -> None:
    info = {
        "music_asset_info": {"highlight_start_times_in_ms": [1500, 44050]},
        "music_consumption_info": {
            "audio_asset_start_time_in_ms": 29000,
            "overlap_duration_in_ms": 72000,
            "should_mute_audio": muted,
        },
    }

    def original(*args: Any) -> dict[str, Any]:
        return {"audio_url": "https://example.com/music.mp4"}

    def run() -> int:
        audio = InstagramExtractor._extract_audio(None, {}, {}, info)
        if muted:
            assert audio is None
        else:
            assert audio["bot_audio"] == "_audio"
            assert audio["bot_audio_start_ms"] == 29000
            assert audio["bot_audio_duration_ms"] == 72000
        return 0

    monkeypatch.setattr(InstagramExtractor, "_extract_audio", original)
    monkeypatch.setattr(gallery_dl, "main", run)
    with pytest.raises(SystemExit) as error:
        _instagram_gallery.main()
    assert error.value.code == 0
