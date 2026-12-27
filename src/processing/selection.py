"""Select scored items for a digest, before enrichment and publication."""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from rich.console import Console

from ..ai.analyzer import ContentAnalyzer
from ..ai.errors import AIProviderUnavailableError
from ..ai.prompting.deduplication import TOPIC_DEDUP_SYSTEM, TOPIC_DEDUP_USER
from ..ai.utils import parse_json_response
from ..models import Config, ContentItem
from . import deduplication, filtering
from .filtering import BalancedDigestResult


@dataclass
class FilteringPipelineResult:
    """Counts before quotas, plus the final selection and its group statistics."""

    threshold_count: int
    topic_dedup_count: int
    balanced_digest: BalancedDigestResult

    @property
    def items(self) -> list[ContentItem]:
        return self.balanced_digest.items

    @property
    def topic_dedup_removed(self) -> int:
        return self.threshold_count - self.topic_dedup_count

    @property
    def balanced_digest_removed(self) -> int:
        return self.topic_dedup_count - len(self.items)


class DigestSelector:
    def __init__(
        self,
        config: Config,
        console: Console,
        icons: dict[str, str],
        get_analyzer: Callable[[], ContentAnalyzer],
    ):
        self.config = config
        self.console = console
        self.icons = icons
        # Filtering an already-scored batch need not initialize an AI client.
        self._get_analyzer = get_analyzer

    async def select(
        self,
        items: list[ContentItem],
        *,
        threshold: float | None = None,
        topic_dedup: bool = True,
        apply_balance: bool = True,
        log: bool = True,
    ) -> FilteringPipelineResult:
        candidates = self._eligible_items(items, threshold)
        threshold_count = len(candidates)
        if log:
            self.console.print(
                f"{self.icons['filter']} Selected {threshold_count} items with profile filters\n"
            )

        if topic_dedup:
            candidates = await self._deduplicate_by_profile(candidates, log=log)
        dedup_count = len(candidates)
        if log and dedup_count < threshold_count:
            self.console.print(
                f"{self.icons['cleanup']} Removed {threshold_count - dedup_count} topic duplicates "
                f"→ {dedup_count} unique items\n"
            )

        balanced = (
            self.balance(candidates, presorted=True, log=log)
            if apply_balance else BalancedDigestResult(items=candidates)
        )
        return FilteringPipelineResult(
            threshold_count=threshold_count,
            topic_dedup_count=dedup_count,
            balanced_digest=balanced,
        )

    def passes_profile_filter(self, item: ContentItem, threshold: float | None = None) -> bool:
        if not item.processing or not item.processing.analysis:
            return False
        if threshold is None:
            profile = item.processing.classification.profile
            settings = self.config.processing.profile_settings.get(profile)
            threshold = settings.threshold if settings else None
        score = item.processing.analysis.score
        return threshold is None or (score is not None and score >= threshold)

    def _eligible_items(self, items: list[ContentItem], threshold: float | None) -> list[ContentItem]:
        return sorted(
            (item for item in items if self.passes_profile_filter(item, threshold)),
            key=filtering.score_of,
            reverse=True,
        )

    async def _deduplicate_by_profile(self, items: list[ContentItem], *, log: bool) -> list[ContentItem]:
        groups: dict[str, list[ContentItem]] = defaultdict(list)
        for item in items:
            groups[item.processing.classification.profile].append(item)

        # Merges retain the original objects; item.id can be shared across profiles.
        kept: set[int] = set()
        for profile, group in groups.items():
            settings = self.config.processing.profile_settings.get(profile)
            if settings is None or settings.topic_dedup:
                group = await self.merge_topic_duplicates(group, log=log)
            kept.update(map(id, group))
        return [item for item in items if id(item) in kept]

    async def merge_topic_duplicates(
        self, items: list[ContentItem], *, log: bool = True
    ) -> list[ContentItem]:
        """Ask the model for topic groups; keep the originals on a recoverable failure."""
        if len(items) < 2:
            return items

        items_text = deduplication.format_topic_items(items)
        try:
            response = await self._get_analyzer().client.complete(
                system=TOPIC_DEDUP_SYSTEM,
                user=TOPIC_DEDUP_USER.format(items=items_text),
            )
            result = parse_json_response(response)
        except AIProviderUnavailableError:
            raise
        except Exception as exc:
            if log:
                self.console.print(f"  dedup: AI call failed ({exc}), skipping", style="yellow", markup=False)
            return items

        if result is None:
            if log:
                self.console.print("[yellow]  dedup: could not parse AI response, skipping[/yellow]")
            return items
        groups = result.get("duplicates")
        if not groups:
            return items
        return deduplication.merge_topic_groups(items, groups, log=self.console.print if log else None)

    def balance(
        self, items: list[ContentItem], *, presorted: bool = False, log: bool = True
    ) -> BalancedDigestResult:
        digest = self.config.digest
        warn = partial(self.console.print, style="yellow", markup=False) if log else None
        result = filtering.apply_balanced_digest(items, digest, presorted=presorted, warn=warn)
        if not log or not result.enabled:
            return result

        self.console.print(
            f"{self.icons['balance']} Balanced digest selected {len(result.items)}/{len(items)} items"
        )
        for key, limit in result.group_limits.items():
            count = result.group_counts.get(key, 0)
            if not count and limit is None:
                continue
            group = digest.category_groups.get(key)
            label = group.name if group and group.name else key
            self.console.print(f"      {self.icons['detail']} {label}: {count}/{limit or 'unlimited'}", markup=False)
        self.console.print("")
        return result
