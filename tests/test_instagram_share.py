from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import httpx
import pytest

from meme_nova.platforms.instagram import (
    InstagramHandler,
    _extract_instagram_shortcode,
    _is_instagram_share_url,
)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.instagram.com/share/BAPFdkhVfA", True),
        ("https://www.instagram.com/share/reel/BAPFdkhVfA/", True),
        ("https://www.instagram.com/share/p/BAPFdkhVfA?igsh=abc", True),
        ("https://instagr.am/share/BAPFdkhVfA", True),
        ("https://www.instagram.com/reel/Dg5sBzFAecT/", False),
        ("https://www.instagram.com/u/holkeres/", False),
        ("https://example.com/share/BAPFdkhVfA", False),
    ],
)
def test_is_instagram_share_url(url: str, expected: bool) -> None:
    assert _is_instagram_share_url(url) is expected


async def test_resolve_share_url_follows_redirect_to_reel() -> None:
    seen_methods: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen_methods.append(request.method)
        assert str(request.url) == "https://www.instagram.com/share/BAPFdkhVfA"
        return httpx.Response(
            302,
            headers={"location": "https://www.instagram.com/reel/Dg5sBzFAecT/?hvrq=abc"},
        )

    handler = InstagramHandler()
    resolved = await handler._resolve_share_url(
        "https://www.instagram.com/share/BAPFdkhVfA",
        transport=httpx.MockTransport(handle),
    )

    assert resolved == "https://www.instagram.com/reel/Dg5sBzFAecT/?hvrq=abc"
    assert _extract_instagram_shortcode(resolved) == "Dg5sBzFAecT"
    assert seen_methods == ["HEAD"]


async def test_resolve_share_url_falls_back_to_get_on_405_and_unwraps_login_next() -> None:
    seen: list[tuple[str, str]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url)))
        if request.method == "HEAD":
            return httpx.Response(405)
        return httpx.Response(
            302,
            headers={"location": "/accounts/login/?next=%2Fp%2FDfnEt_cRteE%2F"},
        )

    handler = InstagramHandler()
    resolved = await handler._resolve_share_url(
        "https://www.instagram.com/share/BAPFdkhVfA",
        transport=httpx.MockTransport(handle),
    )

    assert resolved == "https://www.instagram.com/p/DfnEt_cRteE/"
    assert seen == [
        ("HEAD", "https://www.instagram.com/share/BAPFdkhVfA"),
        ("GET", "https://www.instagram.com/share/BAPFdkhVfA"),
    ]


async def test_resolve_share_url_ignores_off_host_redirect() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302,
            headers={"location": "https://evil.example.com/reel/Dg5sBzFAecT/"},
        )

    handler = InstagramHandler()
    resolved = await handler._resolve_share_url(
        "https://www.instagram.com/share/BAPFdkhVfA",
        transport=httpx.MockTransport(handle),
    )

    assert resolved == "https://www.instagram.com/share/BAPFdkhVfA"


async def test_process_resolves_share_url_before_downloading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    handler = InstagramHandler()
    resolved_url = "https://www.instagram.com/reel/Dg5sBzFAecT/?hvrq=abc"
    resolve_mock = AsyncMock(return_value=resolved_url)
    downloaded_urls: list[str] = []

    def fake_download(url: str) -> list[tuple[bytes, bool]]:
        downloaded_urls.append(url)
        return [(b"video", True)]

    send_mock = AsyncMock(return_value=(42,))
    monkeypatch.setattr(handler, "_resolve_share_url", resolve_mock)
    monkeypatch.setattr(handler, "_download", fake_download)
    monkeypatch.setattr("meme_nova.platforms.instagram.send_media_bytes", send_mock)

    message = SimpleNamespace(chat=SimpleNamespace(id=100))
    result = await handler.process("https://www.instagram.com/share/BAPFdkhVfA", cast(Any, message))

    assert result.ok is True
    assert result.bot_message_ids == (42,)
    resolve_mock.assert_awaited_once_with("https://www.instagram.com/share/BAPFdkhVfA")
    assert downloaded_urls == [resolved_url]


async def test_process_returns_failure_when_share_resolution_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    handler = InstagramHandler()
    monkeypatch.setattr(
        handler,
        "_resolve_share_url",
        AsyncMock(side_effect=httpx.ConnectTimeout("timeout")),
    )

    message = SimpleNamespace(chat=SimpleNamespace(id=100))
    result = await handler.process("https://www.instagram.com/share/BAPFdkhVfA", cast(Any, message))

    assert result.ok is False


async def test_process_skips_when_share_url_redirects_to_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    handler = InstagramHandler()
    monkeypatch.setattr(
        handler,
        "_resolve_share_url",
        AsyncMock(return_value="https://www.instagram.com/holkeres/"),
    )

    message = SimpleNamespace(chat=SimpleNamespace(id=100))
    result = await handler.process("https://www.instagram.com/share/BAPFdkhVfA", cast(Any, message))

    assert result.ok is True
    assert result.bot_message_ids == ()
