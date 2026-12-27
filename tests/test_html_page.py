import asyncio
import base64
from datetime import datetime, timezone

import httpx
import pytest

from src.ai.summarizer import DailySummarizer
from src.common import url_security
from src.models import (
    ArtifactSource,
    ClassificationResult,
    ContentAnalysis,
    ContentArtifact,
    ContentBlock,
    ContentItem,
    ProcessingResult,
    SourceType,
)
from src.processing.linked_pages import image_type, image_width, read_linked_pages
from src.services.html_page import FONT, render_digest_page


def _png(width):
    header = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + width.to_bytes(4, "big")
    return header + b"0" * 4000


PNG = _png(1200)


def _item(item_id="hn:1", url="https://example.com/post", content=None, metadata=None, title="A story"):
    return ContentItem(
        id=item_id,
        source_type=SourceType.HACKERNEWS,
        title=title,
        url=url,
        content=content,
        metadata=metadata or {},
        published_at=datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc),
    )


def _published(item, *, title="A story", summary="What happened.", sources=()):
    item.processing = ProcessingResult(
        classification=ClassificationResult(profile="tech-news", method="source_override"),
        analysis=ContentAnalysis(score=6.4321, reason="r", summary="s"),
        artifacts={
            "en": ContentArtifact(
                language="en",
                title=title,
                blocks=[
                    ContentBlock(id="summary", title="Summary", content=summary, primary=True),
                    ContentBlock(id="background", title="Background", content="Use `uv` here."),
                ],
                sources=list(sources),
            )
        },
    )
    return item


def _render(items, pictures=None):
    view = DailySummarizer().build_view(items, "en")
    return render_digest_page(
        view, date="2026-01-02", total_fetched=9, language="en", pictures=pictures
    )


def test_page_shows_the_story_with_its_picture():
    item = _published(_item(metadata={"discussion_url": "https://news.ycombinator.com/item?id=1"}))
    uri = "data:image/png;base64,AAAA"

    page = _render([item], {item.id: uri})

    assert page.count(uri) == 1
    assert page.count('picture p1"></i>') == 2
    assert "Friday 2 January 2026<br>1 story picked from 9<" in page
    assert "rated 6.4/10" in page
    assert "Use <code>uv</code> here." in page
    assert 'href="https://news.ycombinator.com/item?id=1"' in page


def test_text_from_the_web_cannot_add_markup_or_remote_loads():
    bad = '<script>alert(1)</script><img src="https://evil.example/x">'
    item = _published(
        _item(metadata={"discussion_url": "javascript:alert(1)"}),
        title=bad,
        summary=bad,
        sources=[ArtifactSource(id="s", title=bad, url="javascript:alert(1)")],
    )

    page = _render([item], {item.id: "https://evil.example/pixel.png"})

    assert "<script" not in page
    assert "<img" not in page
    assert "javascript:" not in page
    assert "https://evil.example/pixel.png" not in page
    assert "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:\"" in page


@pytest.mark.parametrize(
    "uri",
    [
        "data:image/png;base64,AAAA)}body{background:url(https://evil.example/x",
        "data:image/png;base64,AAAA</style><script>alert(1)</script>",
        "data:image/svg+xml;base64,AAAA",
        "data:image/png;base64,AAAA\n",
    ],
)
def test_a_picture_cannot_break_out_of_the_stylesheet(uri):
    item = _published(_item())

    page = _render([item], {item.id: uri})

    assert uri not in page
    assert "evil.example" not in page and "<script" not in page
    assert "<i " not in page


def test_contents_lead_to_every_story():
    items = [_published(_item(f"hn:{n}"), title=f"Story {n}") for n in range(1, 25)]

    page = _render(items)

    assert "24 stories picked from 9" in page
    for number in range(1, 25):
        anchor = f"item-tech-news-{number}"
        assert f'<a href="#{anchor}"><span>Story {number}</span><b>6.4</b></a>' in page
        assert page.count(f'<article id="{anchor}">') == 1
    assert 'class="group"' not in page


def test_groups_are_named_in_the_contents():
    items = [_published(_item(f"hn:{n}")) for n in (1, 2)]
    items[1].processing.classification.profile = "research"

    contents = _render(items).partition("<nav")[2].partition("</nav>")[0]

    assert contents.count('<p class="group">') == 2
    assert contents.count("<ol>") == 2


def test_notes_are_left_out_when_there_are_none():
    item = _published(_item())
    assert '<details class="notes">' in _render([item])

    del item.processing.artifacts["en"].blocks[1:]
    page = _render([item])

    assert "What happened." in page
    assert "<details" not in page and "<h3>" not in page


def test_story_without_written_text_falls_back_to_the_analysis():
    item = _published(_item())
    item.processing.artifacts.clear()

    page = _render([item])

    assert "<p>s</p>" in page
    assert "<details" not in page


def test_page_embeds_its_font_and_the_license_ships_with_it():
    page = _render([])

    assert page.count("url(data:font/woff2;base64,") == 1
    assert FONT.stat().st_size < 100_000
    assert "SIL OPEN FONT LICENSE" in (FONT.parent / "OFL.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("down to $2^{52.39}$ steps", "down to 2<sup>52.39</sup> steps"),
        (r"$O(n \log n)$ or \(x_i \le 3\)", "O(n log n) or x<sub>i</sub> ≤ 3"),
        (r"$\frac{a}{b}$, $10^{-3}$", "(a)/(b), 10<sup>−3</sup>"),
        ("rose from $5 to $10", "rose from $5 to $10"),
        ("$5 or 10$ more", "$5 or 10$ more"),
        ("US$5 and C$6", "US$5 and C$6"),
        ("`echo $A$`", "<code>echo $A$</code>"),
        (r"$\unknown{x}$ and $2^{3$", r"$\unknown{x}$ and $2^{3$"),
        ("$x^{<b>}$", "x<sup>&lt;b&gt;</sup>"),
        ("$" + "{" * 60 + "}" * 60 + "$", "$" + "{" * 60 + "}" * 60 + "$"),
    ],
)
def test_simple_maths_is_readable_and_the_rest_is_left_alone(text, expected):
    assert f"<p>{expected}</p>" in _render([_published(_item(), summary=text)])


def test_empty_digest_says_so():
    page = _render([])

    assert "Nothing passed the cutoff out of 9 items." in page
    assert "<nav" not in page and "<main" not in page


def test_image_type_reads_the_bytes():
    assert image_type(PNG) == "image/png"
    assert image_type(b"\xff\xd8\xff123") == "image/jpeg"
    assert image_type(b"RIFF0000WEBPVP8 ") == "image/webp"
    assert image_type(b"<svg xmlns='http://www.w3.org/2000/svg'/>") is None


def test_image_width_is_read_from_each_format():
    jpeg = (
        b"\xff\xd8\xff\xe0\x00\x04ab"
        b"\xff\xc0\x00\x11\x08" + (480).to_bytes(2, "big") + (640).to_bytes(2, "big") + b"0" * 8
    )
    assert image_width(_png(800)) == 800
    assert image_width(jpeg) == 640
    assert image_width(b"GIF89a" + (320).to_bytes(2, "little") + b"00") == 320
    assert image_width(b"RIFF0000WEBPVP8X" + b"0" * 8 + (999).to_bytes(3, "little")) == 1000


def test_small_logo_is_not_used_as_a_picture(public_dns):
    item = _item(metadata={"image_url": "https://example.com/logo.png"}, content="x" * 700)

    pictures = _read([item], lambda request: httpx.Response(200, content=_png(135)))

    assert pictures == {}


@pytest.fixture
def public_dns(monkeypatch):
    async def resolve(hostname, port):
        return {"127.0.0.1"} if hostname == "internal.test" else {"93.184.216.34"}

    monkeypatch.setattr(url_security, "_resolve_hostname", resolve)


def _read(items, handler, **options):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            options.setdefault("add_text", True)
            options.setdefault("pictures", True)
            return await read_linked_pages(items, client=client, **options)

    return asyncio.run(run())


ARTICLE = (
    '<html><head><meta property="og:image" content="/cover.png"></head><body><article>'
    + "<p>The new decoder is much faster than the old one on large machines.</p>" * 8
    + "</article></body></html>"
)


def _site(request):
    if request.url.path == "/cover.png":
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
    return httpx.Response(200, text=ARTICLE, headers={"content-type": "text/html"})


def test_thin_story_gets_article_text_and_picture(public_dns):
    item = _item()

    pictures = _read([item], _site)

    assert pictures == {item.id: "data:image/png;base64," + base64.b64encode(PNG).decode()}
    assert item.content.startswith("Linked article:\n")
    assert "much faster" in item.content


def test_story_with_enough_text_keeps_it(public_dns):
    item = _item(content="x" * 700)

    _read([item], _site)

    assert item.content == "x" * 700


def test_nothing_is_fetched_when_both_options_are_off(public_dns):
    def handler(request):
        raise AssertionError(f"unexpected request: {request.url}")

    assert _read([_item()], handler, add_text=False, pictures=False) == {}


def test_private_addresses_and_non_images_are_refused(public_dns):
    requested = []

    def handler(request):
        requested.append(request.url.host)
        if request.url.path == "/x":
            return httpx.Response(200, content=b"<html>" + b" " * 4000)
        return httpx.Response(
            200,
            text='<meta property="og:image" content="http://internal.test/a.png">',
            headers={"content-type": "text/html"},
        )

    pictures = _read(
        [_item(metadata={"image_url": "https://example.com/x"})], handler
    )

    assert pictures == {}
    assert "internal.test" not in requested


def test_reddit_pages_are_not_requested_but_the_post_picture_is(public_dns):
    requested = []

    def handler(request):
        requested.append(str(request.url))
        return httpx.Response(200, content=PNG)

    item = _item(
        url="https://www.reddit.com/r/python/comments/x/y/",
        metadata={"image_url": "https://preview.redd.it/a.png"},
    )

    assert list(_read([item], handler)) == [item.id]
    assert requested == ["https://preview.redd.it/a.png"]
