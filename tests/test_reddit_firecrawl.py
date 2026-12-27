import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx

from src.models import RedditConfig, RedditSubredditConfig
from src.scrapers.reddit import RedditScraper


def test_subreddit_and_comments_through_firecrawl(monkeypatch):
    monkeypatch.setenv("FIRECRAWL_API_KEY", "fc-test")
    monkeypatch.delenv("REDDIT_SESSION", raising=False)
    now = datetime.now(timezone.utc)
    permalink = "/r/python/comments/abc/hello/"
    post = {
        "id": "abc", "title": "Hello", "subreddit": "python", "author": "a",
        "permalink": permalink, "url": f"https://www.reddit.com{permalink}",
        "created_utc": now.timestamp(), "score": 50, "num_comments": 2,
        "selftext": "body",
    }
    comments = [
        {"author": "mod", "body": "rules", "score": 99, "distinguished": "moderator"},
        {"author": "u", "body": "nice", "score": 3},
    ]
    calls = []

    def handler(request):
        assert request.url.host == "api.firecrawl.dev"
        assert request.headers["Authorization"] == "Bearer fc-test"
        call = json.loads(request.content)["alexandria"]
        calls.append(call)
        data = (
            {"posts": [post]}
            if call["capability"] == "reddit/subreddit-posts"
            else {"comments": comments}
        )
        return httpx.Response(200, json={"data": {"alexandria": [{"data": data}]}})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            config = RedditConfig(
                subreddits=[RedditSubredditConfig(subreddit="python", sort="top")]
            )
            return await RedditScraper(config, client).fetch(now - timedelta(hours=1))

    result = asyncio.run(run())
    assert not result.failures
    items = result.items

    assert [i.title for i in items] == ["Hello"]
    assert items[0].metadata["is_self"] is True
    assert [c.text for c in items[0].comments] == ["nice"]
    assert calls[0]["options"] == {"subreddit": "python", "sort": "top", "timeframe": "day"}
    assert len(calls) == 2
