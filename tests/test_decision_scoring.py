import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from src.ai import client as ai_client_module
from src.ai.analyzer import ContentAnalyzer
from src.ai.client import ChainedAIClient, GeminiClient
from src.ai.decision import DecisionScorer, rubric_scale, to_ten_point
from src.ai.tokens import get_usage_snapshot, reset_usage
from src.models import (
    AIConfig,
    ContentItem,
    DecisionScoringConfig,
    SourceType,
)
from src.processing.profiles import ProfileRegistry

ROOT = Path(__file__).resolve().parents[1]
ANCHORS = [1.0, 3.5, 5.5, 7.5, 9.5]
CONFIG = DecisionScoringConfig.model_validate(
    {
        "models": [
            {"api": "google", "model": "gemini-decision-2", "api_key_env": "GOOGLE_API_KEY"},
            {"api": "openrouter", "model": "subquadratic/subq-snap-1.3", "api_key_env": "OPENROUTER_API_KEY"},
        ]
    }
)


def _profiles():
    return ProfileRegistry.load(ROOT / "profiles", "tech-news")


def _item(content="Some   post\ntext"):
    return ContentItem(
        id="reddit:x:1",
        source_type=SourceType.REDDIT,
        title="A title",
        url="https://example.com/1",
        content=content,
        published_at=datetime.now(timezone.utc),
        profile="tech-news",
    )


@pytest.fixture(autouse=True)
def _keys(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "google-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "router-key")


@pytest.mark.parametrize("path", sorted(ROOT.glob("profiles/*/analysis.md")))
def test_every_shipped_rubric_gives_five_ordered_criteria(path):
    instructions, criteria, anchors = rubric_scale(path.read_text(encoding="utf-8"))

    assert anchors == ANCHORS
    assert len(criteria) == 5
    assert instructions
    assert all(line not in instructions for line in criteria)


def test_prompt_without_a_rubric_is_rejected():
    with pytest.raises(ValueError, match="rubric"):
        rubric_scale("# Goal\n\nScore it.")


def test_position_is_interpolated_between_band_middles():
    assert to_ten_point(0, ANCHORS) == 1.0
    assert to_ten_point(2.5, ANCHORS) == 6.5
    assert to_ten_point(4, ANCHORS) == 9.5
    with pytest.raises(ValueError):
        to_ten_point(4.2, ANCHORS)


def _answer(score):
    return httpx.Response(200, json={"answers": {"importance": {"score": score}}})


def test_google_request_uses_input_and_api_key_header():
    seen = []

    def handler(request):
        seen.append(request)
        return _answer(3)

    scorer = DecisionScorer(CONFIG, transport=httpx.MockTransport(handler))
    score, model = asyncio.run(scorer.score(_profiles().get("tech-news"), "the text"))

    assert (score, model) == (7.5, "gemini-decision-2")
    assert len(seen) == 1
    assert seen[0].headers["x-goog-api-key"] == "google-key"
    body = json.loads(seen[0].content)
    assert body["input"] == "the text"
    assert body["questions"]["importance"]["type"] == "score"


@pytest.mark.parametrize(
    "first",
    [
        httpx.Response(429, json={"error": "quota"}),
        httpx.Response(200, json={"unexpected": True}),
        httpx.Response(200, text="not json"),
    ],
)
def test_backup_model_answers_when_the_first_fails(first):
    seen = []

    def handler(request):
        seen.append(request)
        return first if len(seen) == 1 else _answer(2)

    scorer = DecisionScorer(CONFIG, transport=httpx.MockTransport(handler))
    score, model = asyncio.run(scorer.score(_profiles().get("tech-news"), "the text"))

    assert (score, model) == (5.5, "subquadratic/subq-snap-1.3")
    assert seen[1].headers["Authorization"] == "Bearer router-key"
    assert json.loads(seen[1].content)["state"] == "the text"


@pytest.mark.parametrize("field", ["total_input_tokens", "input_tokens"])
def test_tokens_from_either_api_are_counted(field):
    reset_usage()
    response = httpx.Response(
        200, json={"answers": {"importance": {"score": 2}}, "usage": {field: 85}}
    )
    scorer = DecisionScorer(CONFIG, transport=httpx.MockTransport(lambda r: response))

    asyncio.run(scorer.score(_profiles().get("tech-news"), "the text"))

    assert get_usage_snapshot().total_input_tokens == 85


@pytest.mark.parametrize("offset,expected", [(-1.5, 6.0), (5.0, 10.0)])
def test_offset_shifts_a_models_score_within_the_scale(offset, expected):
    config = CONFIG.model_copy(deep=True)
    config.models[0].offset = offset
    scorer = DecisionScorer(config, transport=httpx.MockTransport(lambda r: _answer(3)))

    score, _ = asyncio.run(scorer.score(_profiles().get("tech-news"), "the text"))

    assert score == expected


def test_all_models_failing_raises():
    scorer = DecisionScorer(
        CONFIG, transport=httpx.MockTransport(lambda request: httpx.Response(503))
    )

    with pytest.raises(RuntimeError, match="All decision models failed"):
        asyncio.run(scorer.score(_profiles().get("tech-news"), "the text"))


def test_analyzer_scores_without_calling_the_chat_model():
    class NoChat:
        async def complete(self, *args, **kwargs):
            raise AssertionError("chat model must not be called for scoring")

    scorer = DecisionScorer(CONFIG, transport=httpx.MockTransport(lambda r: _answer(3.5)))
    analyzer = ContentAnalyzer(NoChat(), _profiles(), scorer=scorer)
    item = _item()

    asyncio.run(analyzer.analyze_batch([item]))

    analysis = item.processing.analysis
    assert analysis.score == 8.5
    assert analysis.summary == "Some post text"
    assert analysis.tags == []


def test_gemini_timeout_moves_on_to_the_next_model(monkeypatch):
    monkeypatch.setattr(ai_client_module, "GEMINI_TIMEOUT_SEC", 0.01)
    gemini = GeminiClient(
        AIConfig(provider="gemini", model="gemini-3.5-flash-lite", api_key_env="GOOGLE_API_KEY")
    )

    async def hang(**kwargs):
        await asyncio.sleep(5)

    monkeypatch.setattr(gemini.client.aio.models, "generate_content", hang)

    class Backup:
        async def complete(self, *args, **kwargs):
            return "from backup"

    chain = ChainedAIClient([gemini.config, gemini.config], clients=[gemini, Backup()])

    assert asyncio.run(chain.complete("system", "user")) == "from backup"
