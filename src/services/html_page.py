"""Render a digest as one self-contained page.

Built from the stories themselves rather than from the Markdown digest, so it can
show pictures and lay each part out. All text comes from the web: everything is
escaped, only http(s) links are kept, and the page may not run scripts or load
anything from the network.
"""

import base64
import html
import re
from datetime import date as Date
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from ..ai.localization import get_labels, is_rtl
from ..ai.summarizer import DailySummaryView, SummaryItemView, _safe_url
from ..models import ContentItem
from .tex import MATHS, maths_html

SOURCE_NAMES = {
    "hackernews": "Hacker News",
    "reddit": "Reddit",
    "rss": "RSS",
    "github": "GitHub",
    "telegram": "Telegram",
    "bluesky": "Bluesky",
}

STYLE = Path(__file__).with_suffix(".css")
# STIX Two Text, cut down to Latin and the symbols tex.py writes. License: fonts/OFL.txt.
FONT = Path(__file__).parent / "fonts" / "stix-two-text.woff2"

PICTURE = re.compile(r"data:image/(?:png|jpeg|gif|webp);base64,[A-Za-z0-9+/]+=*")

PAGE = """<!doctype html>
<html lang="{language}" dir="{direction}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:">
<title>Horizon, {date}</title>
<style>{style}</style>
</head>
<body>
{body}
</body>
</html>
"""


def _text(value: object) -> str:
    """Escape text, keeping `backtick` spans as code and simple $maths$ readable."""
    parts = []
    # Odd parts are code, where a dollar is just a dollar.
    for index, part in enumerate(re.split(r"`([^`\n]+)`", str(value))):
        if index % 2:
            parts.append(f"<code>{html.escape(part, quote=True)}</code>")
            continue
        end = 0
        for match in MATHS.finditer(part):
            parts += [html.escape(part[end:match.start()], quote=True), maths_html(match)]
            end = match.end()
        parts.append(html.escape(part[end:], quote=True))
    return "".join(parts)


def _paragraphs(value: str) -> str:
    return "".join(
        f"<p>{_text(part.strip())}</p>" for part in re.split(r"\n\s*\n", value) if part.strip()
    )


def _link(url: Optional[str], label: str) -> str:
    """label is already escaped; url has been through _safe_url."""
    if not url:
        return label
    return f'<a href="{url}" rel="noopener noreferrer">{label}</a>'


def _long_date(value: str) -> str:
    try:
        day = Date.fromisoformat(value)
    except ValueError:
        return value
    return f"{day:%A} {day.day} {day:%B %Y}"


def _source(item: ContentItem) -> str:
    """The name that says most about where a story comes from."""
    meta = item.metadata
    if meta.get("feed_name"):
        return str(meta["feed_name"])
    if meta.get("subreddit"):
        return f"r/{meta['subreddit']}"
    host = urlsplit(str(item.url)).hostname or ""
    return host.removeprefix("www.") or SOURCE_NAMES.get(item.source_type.value, item.source_type.value)


def _facts(view_item: SummaryItemView) -> list[str]:
    item = view_item.item
    meta = item.metadata
    facts = [_source(item)]
    platform = SOURCE_NAMES.get(item.source_type.value, item.source_type.value)
    if item.source_type.value != "rss" and not meta.get("subreddit") and platform != facts[0]:
        facts.append(f"via {platform}")
    if item.author:
        facts.append(f"by {item.author}")
    published = item.published_at
    facts.append(f"{published.day} {published:%b, %H:%M}")
    if meta.get("score"):
        facts.append(f"{meta['score']} points")
    score = view_item.score
    facts.append(f"rated {score:.1f}/10" if isinstance(score, (int, float)) else "not rated")
    return [_text(fact) for fact in facts]


def _links(item: ContentItem, language: str) -> str:
    url = _safe_url(item.url)
    label = _text(get_labels(language)["discussion"])
    comments = item.metadata.get("descendants") or item.metadata.get("num_comments")
    if comments:
        label += f", {_text(comments)} comments"
    discussion = item.metadata.get("discussion_url")
    links = []
    if url and str(discussion) != str(item.url):
        links.append(_link(url, "Read the article"))
    if discussion and _safe_url(discussion):
        links.append(_link(_safe_url(discussion), label))
    return f'<p class="links">{"".join(links)}</p>' if links else ""


def _content(view_item: SummaryItemView, language: str) -> tuple[str, str]:
    """The story text, and the notes that go beside it."""
    processing = view_item.item.processing
    artifact = processing.artifacts.get(language) if processing else None
    if not artifact:
        analysis = processing.analysis if processing else None
        return _paragraphs(analysis.summary if analysis else ""), ""

    summary = "".join(_paragraphs(block.content) for block in artifact.blocks if block.primary)
    notes = [(block.title, _paragraphs(block.content)) for block in artifact.blocks if not block.primary]
    if artifact.sources:
        sources = "".join(
            f"<li>{_link(_safe_url(source.url), _text(source.title))}</li>" for source in artifact.sources
        )
        notes.append((get_labels(language)["references"], f"<ul>{sources}</ul>"))
    return summary, "".join(
        f"<section><h3>{_text(title)}</h3>{content}</section>" for title, content in notes if content
    )


def _contents_row(view_item: SummaryItemView, picture: str) -> str:
    score = view_item.score
    rating = f"<b>{score:.1f}</b>" if isinstance(score, (int, float)) else ""
    return f'<li><a href="#{view_item.anchor_id}"><span>{_text(view_item.title)}</span>{picture}{rating}</a></li>'


def _story(view_item: SummaryItemView, picture: str, language: str) -> str:
    item = view_item.item
    summary, notes = _content(view_item, language)
    facts = "".join(f"<span>{fact}</span>" for fact in _facts(view_item))
    if notes:
        notes = f'<details class="notes"><summary>Background and discussion</summary>{notes}</details>'
    return (
        f'<article id="{view_item.anchor_id}"><div class="side">{picture}<p class="facts">{facts}</p></div>'
        f'<div class="main"><h2>{_link(_safe_url(item.url), _text(view_item.title))}</h2>'
        f"{summary}{_links(item, language)}</div>{notes}</article>"
    )


def _style(pictures: list[str]) -> str:
    font = base64.b64encode(FONT.read_bytes()).decode()
    return (
        '@font-face { font-family: "STIX Two Text"; font-weight: 400 700; '
        f'src: url(data:font/woff2;base64,{font}) format("woff2"); }}\n'
        + STYLE.read_text(encoding="utf-8")
        + "".join(f".p{number} {{ content: url({uri}); }}\n" for number, uri in enumerate(pictures, start=1))
    )


def render_digest_page(
    view: DailySummaryView,
    *,
    date: str,
    total_fetched: int,
    language: str,
    pictures: Optional[dict[str, str]] = None,
) -> str:
    # Pictures go into the style sheet, so anything but plain base64 is refused.
    pictures = {key: uri for key, uri in (pictures or {}).items() if PICTURE.fullmatch(uri)}
    used = []
    contents = []
    stories = []
    for group in view.groups:
        if len(view.groups) > 1:
            contents.append(f'<p class="group">{_text(group.name)}</p>')
        rows = []
        for view_item in group.items:
            picture = ""
            if view_item.item.id in pictures:
                used.append(pictures[view_item.item.id])
                picture = f'<i class="picture p{len(used)}"></i>'
            rows.append(_contents_row(view_item, picture))
            stories.append(_story(view_item, picture, language))
        contents.append(f"<ol>{''.join(rows)}</ol>")

    count = len(stories)
    if count:
        picked = f"{count} {'story' if count == 1 else 'stories'} picked from {total_fetched}"
    else:
        picked = f"Nothing passed the cutoff out of {total_fetched} items."
    body = f"<header><h1>Horizon</h1><p>{html.escape(_long_date(date))}<br>{picked}</p></header>"
    if stories:
        body += f'<nav class="toc" aria-label="Stories, with rating">{"".join(contents)}</nav>'
        body += f'<main>{"".join(stories)}</main>'
    return PAGE.format(
        language=html.escape(language, quote=True),
        direction="rtl" if is_rtl(language) else "ltr",
        date=html.escape(date),
        style=_style(used),
        body=body,
    )
