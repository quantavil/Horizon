"""Read the page behind each selected story: its picture and its text.

Runs after selection, so it costs at most one page and one picture per story in
the digest. Every request goes through the SSRF-safe helper with a size limit,
because both addresses come from the web.
"""

import asyncio
import base64
import logging
from typing import Optional
from urllib.parse import urljoin, urlsplit

import httpx
import trafilatura
from bs4 import BeautifulSoup

from ..common.url_security import (
    DEFAULT_MAX_ARTICLE_BYTES,
    ResponseTooLargeError,
    UnsafeURLError,
    safe_request,
)
from ..extractors.trafilatura import ARTICLE_HEADERS, _decode_page
from ..models import ContentItem

logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 3 * 1024 * 1024
# Smaller files are tracking pixels and favicons rather than pictures.
MIN_IMAGE_BYTES = 2 * 1024
# A story with less source text than this gets the article text added.
THIN_CONTENT_CHARS = 600
# Narrower pictures are logos and avatars, not something to show above a story.
MIN_IMAGE_WIDTH = 300
CONCURRENCY = 4
TIMEOUT_SEC = 20.0


def image_type(data: bytes) -> Optional[str]:
    """Identify a picture by its first bytes, whatever the server calls it."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        return "image/avif"
    return None


def image_width(data: bytes) -> Optional[int]:
    """Pixel width from a PNG, GIF, JPEG or WebP header; None if it is not found."""
    kind = image_type(data)
    if kind == "image/png":
        return int.from_bytes(data[16:20], "big")
    if kind == "image/gif":
        return int.from_bytes(data[6:8], "little")
    if kind == "image/webp":
        if data[12:16] == b"VP8X":
            return int.from_bytes(data[24:27], "little") + 1
        if data[12:16] == b"VP8 ":
            return int.from_bytes(data[26:28], "little") & 0x3FFF
        if data[12:16] == b"VP8L":
            return (int.from_bytes(data[21:23], "little") & 0x3FFF) + 1
    if kind == "image/jpeg":
        # Walk the segments to the start-of-frame marker, which holds the size.
        offset = 2
        while offset + 9 <= len(data) and data[offset] == 0xFF:
            marker = data[offset + 1]
            if marker == 0xFF:
                offset += 1
                continue
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                return int.from_bytes(data[offset + 7:offset + 9], "big")
            offset += 2 + int.from_bytes(data[offset + 2:offset + 4], "big")
    return None


def _is_reddit_page(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host == "reddit.com" or host.endswith(".reddit.com")


async def _get(client: httpx.AsyncClient, url: str, max_bytes: int) -> Optional[httpx.Response]:
    try:
        response = await safe_request(
            client, "GET", url, headers=ARTICLE_HEADERS, max_bytes=max_bytes
        )
        response.raise_for_status()
    except (httpx.HTTPError, UnsafeURLError, ResponseTooLargeError, ValueError) as exc:
        logger.info("Could not read %s: %s", url, exc)
        return None
    return response


def _page_images(html: str, page_url: str) -> list[str]:
    """Pictures a page names as its own, best first."""
    soup = BeautifulSoup(html, "html.parser")
    urls = []
    for selector in (
        'meta[property="og:image:secure_url"]',
        'meta[property="og:image"]',
        'meta[name="twitter:image"]',
        'meta[name="twitter:image:src"]',
        'link[rel="image_src"]',
    ):
        for tag in soup.select(selector):
            value = str(tag.get("content") or tag.get("href") or "").strip()
            if value:
                urls.append(urljoin(page_url, value))
    return list(dict.fromkeys(urls))


async def _data_uri(client: httpx.AsyncClient, url: str) -> Optional[str]:
    response = await _get(client, url, MAX_IMAGE_BYTES)
    if response is None or len(response.content) < MIN_IMAGE_BYTES:
        return None
    kind = image_type(response.content)
    width = image_width(response.content)
    if not kind or (width is not None and width < MIN_IMAGE_WIDTH):
        return None
    return f"data:{kind};base64,{base64.b64encode(response.content).decode('ascii')}"


async def _read_item(
    client: httpx.AsyncClient, item: ContentItem, add_text: bool, pictures: bool
) -> Optional[str]:
    url = str(item.url)
    # The scraper may already know the post's own picture.
    candidates = [str(item.metadata["image_url"])] if item.metadata.get("image_url") else []
    wants_text = add_text and len(item.content or "") < THIN_CONTENT_CHARS

    # A Reddit self post links to Reddit itself, which blocks this kind of request.
    if (wants_text or pictures) and not _is_reddit_page(url):
        response = await _get(client, url, DEFAULT_MAX_ARTICLE_BYTES)
        if response is not None:
            if image_type(response.content):
                candidates.insert(0, url)
            elif "html" in response.headers.get("content-type", "").lower():
                html = _decode_page(response)
                candidates += _page_images(html, str(response.request.url))
                if wants_text:
                    text = await asyncio.to_thread(trafilatura.extract, html)
                    if text:
                        item.content = "\n\n".join(
                            part for part in (item.content, f"Linked article:\n{text}") if part
                        )

    if pictures:
        for candidate in candidates[:3]:
            uri = await _data_uri(client, candidate)
            if uri:
                return uri
    return None


async def read_linked_pages(
    items: list[ContentItem],
    *,
    add_text: bool,
    pictures: bool,
    client: Optional[httpx.AsyncClient] = None,
) -> dict[str, str]:
    """Add article text to thin stories and return pictures by item ID.

    Pictures are returned as data URIs instead of being stored on the item, whose
    metadata reaches prompts. A page that cannot be read is skipped.
    """
    semaphore = asyncio.Semaphore(CONCURRENCY)

    async def read(http: httpx.AsyncClient, item: ContentItem) -> Optional[str]:
        async with semaphore:
            try:
                return await _read_item(http, item, add_text, pictures)
            except Exception as exc:  # A bad page must not stop the digest.
                logger.warning("Reading %s failed: %s", item.url, exc)
                return None

    if client is None:
        async with httpx.AsyncClient(timeout=TIMEOUT_SEC) as own:
            found = await asyncio.gather(*(read(own, item) for item in items))
    else:
        found = await asyncio.gather(*(read(client, item) for item in items))
    return {item.id: uri for item, uri in zip(items, found) if uri}
