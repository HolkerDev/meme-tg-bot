import asyncio
import logging
import re
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from telegram import Message
from yt_dlp import YoutubeDL
from yt_dlp.networking.impersonate import ImpersonateTarget
from yt_dlp.utils import DownloadError

from . import gallery_dl
from ._media import send_media_bytes
from .base import (
    DEFAULT_MAX_DURATION_SECONDS,
    TELEGRAM_BOT_UPLOAD_LIMIT_BYTES,
    Platform,
    ProcessResult,
    host_matches,
)

logger = logging.getLogger(__name__)

INSTAGRAM_SHORTCODE_RE = re.compile(
    r"(?:instagram\.com|instagr\.am)/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)"
)
INSTAGRAM_SHARE_RE = re.compile(
    r"(?:instagram\.com|instagr\.am)/share/(?:(?:p|reel|reels|tv)/)?([A-Za-z0-9_-]+)"
)
SHARE_RESOLVE_TIMEOUT_SECONDS = 10.0
SHARE_RESOLVE_MAX_REDIRECTS = 5


def _extract_instagram_shortcode(url: str) -> str | None:
    match = INSTAGRAM_SHORTCODE_RE.search(url)
    return match.group(1) if match else None


def _is_instagram_share_url(url: str) -> bool:
    return INSTAGRAM_SHARE_RE.search(url) is not None


class InstagramHandler:
    platform = Platform.INSTAGRAM
    hosts = ("instagram.com", "instagr.am")

    def __init__(
        self,
        username: str | None = None,
        password: str | None = None,
        session_file: str | None = None,
        cookies_file: str | None = None,
    ) -> None:
        self._username = username
        self._password = password
        self._cookies_file = cookies_file
        self._max_duration = DEFAULT_MAX_DURATION_SECONDS
        self._max_filesize = TELEGRAM_BOT_UPLOAD_LIMIT_BYTES

    def matches(self, url: str) -> bool:
        return host_matches(url, self.hosts)

    async def _resolve_share_url(
        self,
        url: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> str:
        current = url
        async with httpx.AsyncClient(
            follow_redirects=False,
            timeout=SHARE_RESOLVE_TIMEOUT_SECONDS,
            transport=transport,
        ) as client:
            for _ in range(SHARE_RESOLVE_MAX_REDIRECTS):
                response = await client.head(current)
                if response.status_code == 405:
                    response = await client.get(current)
                if not response.is_redirect:
                    return current
                location: str | None = response.headers.get("location")
                if not location:
                    return current
                next_url = urljoin(current, location)
                if not host_matches(next_url, self.hosts):
                    return current
                if _extract_instagram_shortcode(next_url):
                    return next_url
                parsed = urlparse(next_url)
                if parsed.path.startswith("/accounts/login"):
                    next_targets = parse_qs(parsed.query).get("next")
                    if next_targets:
                        candidate = urljoin(next_url, next_targets[0])
                        if host_matches(candidate, self.hosts) and _extract_instagram_shortcode(
                            candidate
                        ):
                            return candidate
                    return current
                current = next_url
        return current

    async def process(self, url: str, message: Message) -> ProcessResult:
        shortcode = _extract_instagram_shortcode(url)
        if not shortcode and _is_instagram_share_url(url):
            try:
                resolved_url = await self._resolve_share_url(url)
            except httpx.HTTPError:
                logger.exception("failed to resolve instagram share url=%s", url)
                return ProcessResult.failure()
            shortcode = _extract_instagram_shortcode(resolved_url)
            if shortcode:
                logger.info(
                    "resolved instagram share url=%s to shortcode=%s",
                    url,
                    shortcode,
                )
                url = resolved_url
        if not shortcode:
            logger.info("instagram link is not a post: %s", url)
            return ProcessResult.skipped()

        try:
            items = await asyncio.to_thread(self._download, url)
        except DownloadError:
            logger.exception("yt-dlp failed for instagram %s, trying gallery-dl", shortcode)
            return await self._fallback_gallery_dl(url, message)
        except Exception:
            logger.exception("failed to fetch instagram post %s", shortcode)
            return ProcessResult.failure()

        if items is None:
            return await self._fallback_gallery_dl(url, message)

        if not items:
            logger.info("instagram post %s has no media", shortcode)
            return ProcessResult.skipped()

        try:
            return await self._send(url, message, items)
        except Exception:
            logger.exception("failed to send instagram media for %s", shortcode)
            return ProcessResult.failure()

    async def _send(
        self, url: str, message: Message, items: list[tuple[bytes, bool]]
    ) -> ProcessResult:
        bot_message_ids = await send_media_bytes(message, items)
        return ProcessResult.success(*bot_message_ids)

    async def _fallback_gallery_dl(self, url: str, message: Message) -> ProcessResult:
        logger.info("trying gallery-dl for instagram url=%s", url)
        items = await asyncio.to_thread(
            gallery_dl.download_media, url, self._max_filesize, self._cookies_file
        )
        if not items:
            logger.info("gallery-dl found no media url=%s", url)
            return ProcessResult.skipped()
        try:
            return await self._send(url, message, items)
        except Exception:
            logger.exception("gallery-dl send failed url=%s", url)
            return ProcessResult.failure()

    def _build_ydl_opts(self, tmpdir: str) -> dict[str, object]:
        opts: dict[str, object] = {
            "format": "b[height<=720][ext=mp4]/b[ext=mp4]/b",
            "outtmpl": str(Path(tmpdir) / "%(id)s.%(ext)s"),
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "noplaylist": True,
            "max_filesize": self._max_filesize,
            # Instagram blocks non-browser TLS fingerprints; requires curl_cffi.
            # Do not pass cookies here: stale/challenged sessions break the
            # logged-in API path. Cookies are used only for gallery-dl (photos).
            "impersonate": ImpersonateTarget.from_str("chrome"),
        }
        return opts

    def _download(self, url: str) -> list[tuple[bytes, bool]] | None:
        with tempfile.TemporaryDirectory() as tmpdir:
            opts = self._build_ydl_opts(tmpdir)
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
            if info is None:
                return None
            files = sorted(Path(tmpdir).iterdir())
            items: list[tuple[bytes, bool]] = []
            for f in files:
                if not f.is_file():
                    continue
                if f.stat().st_size > self._max_filesize:
                    continue
                ext = f.suffix.lower()
                is_video = ext in {".mp4", ".mov", ".webm", ".mkv"}
                items.append((f.read_bytes(), is_video))
            return items
