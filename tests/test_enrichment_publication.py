import asyncio
from datetime import datetime, timezone
from io import StringIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from rich.console import Console

from src.ai.enricher import EnrichmentBatchResult
from src.ai.tokens import record_usage, reset_usage
from src.models import (
    AIConfig,
    ClassificationResult,
    Config,
    ContentAnalysis,
    ContentArtifact,
    ContentBlock,
    ContentItem,
    ProcessingResult,
    SourcesConfig,
    SourceType,
)
from src.orchestrator import HorizonOrchestrator
from src.scrapers.collector import FetchReport, SourceFetchOutcome
from src.storage.manager import StorageManager


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    config = Config(
        ai=AIConfig(provider="openai", model="test", api_key_env="TEST_API_KEY", languages=["zh"]),
        sources=SourcesConfig(),
    )
    orchestrator = HorizonOrchestrator(
        config, StorageManager(str(tmp_path / "data")),
        console=Console(file=StringIO()),
    )
    items = [
        ContentItem(
            id=f"rss:test:{index}", source_type=SourceType.RSS,
            title=f"Original English title {index}",
            url=f"https://example.com/{index}",
            published_at=datetime.now(timezone.utc),
            processing=ProcessingResult(
                classification=ClassificationResult(profile="tech-news", method="source_override"),
                analysis=ContentAnalysis(score=8, reason="test", summary="English analysis fallback."),
            ),
        )
        for index in range(2)
    ]
    report = FetchReport([SourceFetchOutcome("RSS Feeds", "success", items)])
    monkeypatch.setattr(orchestrator.collector, "fetch", AsyncMock(return_value=report))
    orchestrator.ai_client = AsyncMock()
    monkeypatch.setattr("src.ai.analyzer.ContentAnalyzer.analyze_batch", AsyncMock(return_value=items))
    monkeypatch.setattr(orchestrator, "select_digest_items", AsyncMock(return_value=SimpleNamespace(items=items)))
    monkeypatch.chdir(tmp_path)
    return orchestrator, items


def test_run_counts_current_tokens_and_skips_filtered_languages(pipeline, request):
    request.addfinalizer(reset_usage)
    orchestrator, _ = pipeline
    orchestrator.select_digest_items.return_value.items = []

    def analyze(batch):
        record_usage("openai", 1200, 30)
        return batch

    orchestrator.analyzer.analyze_batch.side_effect = analyze
    record_usage("previous-run", 50)
    asyncio.run(orchestrator.run())

    output = " ".join(orchestrator.console.file.getvalue().split())
    assert "Horizon completed successfully" in output
    assert "Analysis 2 succeeded, 0 failed" in output
    assert "Selection 0 selected" in output
    assert "Enrichment Skipped" in output
    assert "Saved locally: ZH" in output
    assert "Tokens 1,230 (in: 1,200, out: 30) via openai" in output
    assert "previous-run" not in output


@pytest.mark.parametrize("shared_id", [False, True])
def test_partial_enrichment_excludes_failures_from_digest_and_delivery(pipeline, tmp_path, monkeypatch, shared_id):
    orchestrator, items = pipeline
    successful, failed = items
    if shared_id:
        # The same source item can be routed to multiple processing profiles.
        failed.id = successful.id
        failed.processing.classification.profile = "tech-blog"
    successful.processing.artifacts["zh"] = ContentArtifact(
        language="zh", title="中文标题",
        blocks=[ContentBlock(id="summary", title="摘要", content="中文摘要。", primary=True)],
    )
    monkeypatch.setattr(orchestrator, "enrich_items", AsyncMock(return_value=EnrichmentBatchResult(
        succeeded_ids=[successful.id], failures={failed.id: "Invalid enrichment tool plan"},
    )))

    asyncio.run(orchestrator.run())

    output = " ".join(orchestrator.console.file.getvalue().split())
    assert "Horizon completed with warnings" in output
    assert "Enrichment 1 succeeded, 1 failed" in output
    summary_path, = orchestrator.storage.summaries_dir.glob("*.md")
    summary = summary_path.read_text(encoding="utf-8")
    assert "从 2 条内容中筛选出 1 条重要资讯" in summary
    assert "中文标题" in summary
    assert "中文摘要。" in summary
    assert "Original English title" not in summary
    assert "English analysis fallback" not in summary
    assert str(failed.url) not in summary


def test_all_analysis_failures_abort_publication(pipeline):
    orchestrator, items = pipeline
    items[0].processing = None
    items[1].processing.analysis.score = None
    orchestrator.select_digest_items.return_value = SimpleNamespace(items=[])

    with pytest.raises(RuntimeError, match="AI analysis failed for all 2 items"):
        asyncio.run(orchestrator.run())

    orchestrator.select_digest_items.assert_not_awaited()
    assert not list(orchestrator.storage.summaries_dir.glob("*.md"))


def test_brackets_in_failed_enrichment_ids_are_printed_as_text(pipeline, monkeypatch):
    orchestrator, items = pipeline
    failed_id = "gdelt:article:https://example.com/?path=[/app]"
    monkeypatch.setattr("src.orchestrator.ContentEnricher.enrich_batch", AsyncMock(return_value=EnrichmentBatchResult(
        succeeded_ids=[items[0].id], failures={failed_id: "Invalid enrichment tool plan"},
    )))

    asyncio.run(orchestrator.enrich_items(items))

    assert failed_id in "".join(orchestrator.console.file.getvalue().split())


def test_all_enrichment_failures_abort_publication(pipeline, tmp_path, monkeypatch):
    orchestrator, items = pipeline
    monkeypatch.setattr(orchestrator, "enrich_items", AsyncMock(return_value=EnrichmentBatchResult(
        failures={item.id: "Invalid enrichment tool plan" for item in items},
    )))

    with pytest.raises(RuntimeError, match="Enrichment failed for all 2 selected items"):
        asyncio.run(orchestrator.run())

    output = " ".join(orchestrator.console.file.getvalue().split())
    assert "Horizon failed" in output
    assert "Enrichment 0 succeeded, 2 failed" in output
    assert "Publication" not in output
    assert not list(orchestrator.storage.summaries_dir.glob("*.md"))


def test_empty_selection_still_publishes_empty_digest(pipeline, monkeypatch):
    orchestrator, items = pipeline
    items[0].processing.analysis.score = 0
    items[1].processing.analysis.score = None
    monkeypatch.setattr(orchestrator, "select_digest_items", AsyncMock(return_value=SimpleNamespace(items=[])))
    monkeypatch.setattr(orchestrator, "enrich_items", AsyncMock(return_value=EnrichmentBatchResult()))

    asyncio.run(orchestrator.run())

    output = " ".join(orchestrator.console.file.getvalue().split())
    assert "Horizon completed with warnings" in output
    assert "Analysis 1 succeeded, 1 failed" in output
    assert len(list(orchestrator.storage.summaries_dir.glob("*.md"))) == 1


def test_publisher_writes_only_the_artifacts_for_each_language(pipeline):
    orchestrator, items = pipeline
    publisher = orchestrator.publisher
    publisher.languages = ["zh", "en"]
    for item, lang in zip(items, publisher.languages, strict=True):
        item.processing.artifacts[lang] = ContentArtifact(
            language=lang, title=f"Title {lang}",
            blocks=[ContentBlock(id="summary", title="Summary", content="Text", primary=True)],
        )

    asyncio.run(publisher.publish(items, total_fetched=5, date="2026-04-01"))

    for lang, other in (("zh", "en"), ("en", "zh")):
        text = (orchestrator.storage.summaries_dir / f"horizon-2026-04-01-{lang}.md").read_text(encoding="utf-8")
        assert f"Title {lang}" in text
        assert f"Title {other}" not in text
