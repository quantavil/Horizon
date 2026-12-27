import asyncio
from datetime import datetime, timedelta, timezone

import httpx

from src.models import RedditConfig, RedditSubredditConfig
from src.scrapers.reddit import RedditScraper


def _fetch(handler):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            config = RedditConfig(
                subreddits=[RedditSubredditConfig(subreddit="python")],
                fetch_comments=0,
            )
            since = datetime.now(timezone.utc) - timedelta(hours=1)
            result = await RedditScraper(config, client).fetch(since)
            await client.get("https://example.com/")
            return result

    return asyncio.run(run())


def test_session_cookie_is_sent_to_reddit_only(monkeypatch):
    monkeypatch.setenv("REDDIT_SESSION", "abc")
    monkeypatch.setenv("FIRECRAWL_API_KEY", "fc-test")  # the cookie wins
    stamp = int(datetime.now(timezone.utc).timestamp() * 1000)
    html = (
        f'<div class="thing link self" data-fullname="t3_x1" data-score="50" '
        f'data-timestamp="{stamp}" data-subreddit="python">'
        '<a class="title">Hello</a></div>'
    )
    seen = {}

    def handler(request):
        seen[request.url.host] = request.headers.get("cookie")
        return httpx.Response(200, text=html)

    result = _fetch(handler)

    assert [i.title for i in result.items] == ["Hello"]
    assert seen == {"old.reddit.com": "reddit_session=abc", "example.com": None}


def test_rejected_session_cookie_is_reported(monkeypatch):
    monkeypatch.setenv("REDDIT_SESSION", "expired")

    def handler(request):
        if request.url.path.startswith("/r/"):
            return httpx.Response(302, headers={"Location": "/login/?reason=x"})
        return httpx.Response(200, text="log in")

    result = _fetch(handler)

    assert "REDDIT_SESSION is wrong or expired" in result.failures["r/python"]


def test_self_post_text_is_read_from_the_comment_page(monkeypatch):
    monkeypatch.setenv("REDDIT_SESSION", "abc")
    stamp = int(datetime.now(timezone.utc).timestamp() * 1000)
    post = (
        f'<div class="thing link self" data-fullname="t3_x1" data-score="50" '
        f'data-timestamp="{stamp}" data-subreddit="python">'
        '<a class="title">Hello</a>{body}</div>'
    )
    comment_page = (
        '<div class="side"><div class="usertext-body"><div class="md">Sidebar rules</div></div></div>'
        '<div id="siteTable">'
        + post.format(body='<div class="usertext-body"><div class="md">The post text'
            ' <a href="https://preview.redd.it/pic.png?s=1">pic</a></div></div>')
        + "</div>"
        '<div class="comment" data-fullname="t1_c1"><div class="usertext-body">'
        '<div class="md">A reply</div></div></div>'
    )

    def handler(request):
        if "/comments/" in request.url.path:
            return httpx.Response(200, text=comment_page)
        return httpx.Response(200, text=post.format(body=""))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            config = RedditConfig(
                subreddits=[RedditSubredditConfig(subreddit="python")],
                fetch_comments=3,
            )
            since = datetime.now(timezone.utc) - timedelta(hours=1)
            return await RedditScraper(config, client).fetch(since)

    (item,) = asyncio.run(run()).items

    assert item.content == "The post text\npic"
    assert item.metadata["image_url"] == "https://preview.redd.it/pic.png?s=1"
    assert [c.text for c in item.comments] == ["A reply"]
