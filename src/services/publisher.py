"""Save localized digests as Markdown and, optionally, an HTML page."""

from dataclasses import dataclass

from rich.console import Console

from ..ai.summarizer import DailySummarizer
from ..common.files import atomic_write_text
from ..models import Config, ContentItem
from ..processing import ProfileRegistry
from ..storage.manager import StorageManager
from .html_page import render_digest_page


@dataclass
class PublishedDigest:
    """A saved local digest."""

    language: str


def localized_items(items: list[ContentItem], language: str) -> list[ContentItem]:
    """A story can succeed in one profile or language and fail in another."""
    return [item for item in items if item.processing and language in item.processing.artifacts]


class DigestPublisher:
    def __init__(
        self,
        config: Config,
        storage: StorageManager,
        profiles: ProfileRegistry,
        console: Console,
        icons: dict[str, str],
    ):
        self.storage = storage
        self.console = console
        self.icons = icons
        self.languages = config.ai.languages
        self.save_html = config.digest.html
        self.summarizer = DailySummarizer(
            profile_names=profiles.names, profile_order=profiles.digest_order(config.digest)
        )

    async def publish(
        self,
        items: list[ContentItem],
        *,
        total_fetched: int,
        date: str,
        pictures: dict[str, str] | None = None,
    ) -> list[PublishedDigest]:
        published = []
        for lang in self.languages:
            localized = localized_items(items, lang)
            summary = await self.summarizer.generate_summary(localized, date, total_fetched, language=lang)
            path = self.storage.save_daily_summary(date, summary, language=lang)
            self.console.print(f"{self.icons['save']} Saved {lang.upper()} summary to: {path}\n", markup=False)
            if self.save_html:
                self._save_html(localized, path, date, total_fetched, lang, pictures)
            published.append(PublishedDigest(lang))
        return published

    def _save_html(self, items, markdown_path, date, total_fetched, lang, pictures) -> None:
        # The Markdown file is already saved, so a failed page only warns.
        try:
            page = render_digest_page(
                self.summarizer.build_view(items, lang),
                date=date, total_fetched=total_fetched, language=lang, pictures=pictures,
            )
            path = markdown_path.with_suffix(".html")
            atomic_write_text(path, page)
        except (OSError, ValueError) as exc:
            self.console.print(
                f"{self.icons['warning']} Failed to save {lang.upper()} HTML page: {exc}\n",
                style="yellow", markup=False,
            )
            return
        self.console.print(f"{self.icons['save']} Saved {lang.upper()} HTML page to: {path}\n", markup=False)
