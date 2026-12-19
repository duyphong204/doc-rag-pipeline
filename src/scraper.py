"""Zendesk Help Center article scraper for OptiSigns documentation."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup
from markdownify import markdownify as md

BASE_URL = "https://support.optisigns.com/api/v2/help_center/en-us/articles.json?per_page=100"
DEFAULT_MIN_ARTICLES = 35
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"

AD_PATTERN = re.compile(
    r"(^|[-_])(ads?|advert(isement)?|sponsor(ed)?)([-_]|$)",
    re.IGNORECASE,
)
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


def sanitize_filename(name: str) -> str:
    """Return a filesystem-safe filename stem."""
    cleaned = INVALID_FILENAME_CHARS.sub("-", name).strip(" .")
    return cleaned or "untitled"


def extract_slug(article: dict[str, Any]) -> str:
    """Extract a clean slug from the article payload."""
    slug = (article.get("slug") or "").strip()
    if slug:
        return sanitize_filename(slug)

    html_url = (article.get("html_url") or "").strip()
    if html_url:
        last_segment = html_url.rstrip("/").split("/")[-1]
        if last_segment:
            return sanitize_filename(last_segment)

    title = (article.get("title") or "").strip()
    if title:
        slugified = re.sub(r"[^a-zA-Z0-9]+", "-", title.lower()).strip("-")
        if slugified:
            return sanitize_filename(slugified)

    return str(article.get("id", "article"))


def clean_html_to_markdown(html_content: str) -> str:
    """Strip noisy tags/ads from HTML and convert to clean Markdown."""
    soup = BeautifulSoup(html_content, "html.parser")

    for tag in soup(["script", "style", "nav", "noscript", "iframe"]):
        tag.decompose()

    for tag in list(soup.find_all(True)):
        if tag.attrs is None:
            continue
        classes = " ".join(tag.get("class") or [])
        tag_id = tag.get("id") or ""
        if AD_PATTERN.search(classes) or AD_PATTERN.search(tag_id):
            tag.decompose()

    markdown = md(
        str(soup),
        heading_style="ATX",
        bullets="-",
    )
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip()
    return markdown


def is_valid_article(article: dict[str, Any]) -> bool:
    """Return True if the article is published and has non-empty body content."""
    if article.get("draft", False):
        return False
    body = (article.get("body") or "").strip()
    if not body:
        return False
    soup = BeautifulSoup(body, "html.parser")
    return bool(soup.get_text(strip=True))


def fetch_articles(
    base_url: str = BASE_URL,
    min_articles: int = DEFAULT_MIN_ARTICLES,
    timeout: int = 30,
) -> list[dict[str, Any]]:
    """Fetch newest non-draft, non-empty articles from Zendesk Help Center API."""
    articles: list[dict[str, Any]] = []
    next_url: str | None = base_url
    is_first_page = True

    session = requests.Session()
    session.headers.update({"Accept": "application/json"})

    while next_url and len(articles) < min_articles:
        logger.info("Fetching: %s", next_url)
        params = {"sort_by": "updated_at", "sort_order": "desc"} if is_first_page else None
        is_first_page = False

        response = session.get(next_url, params=params, timeout=timeout)
        response.raise_for_status()
        payload = response.json()

        page_articles = payload.get("articles") or []
        valid_on_page = [a for a in page_articles if is_valid_article(a)]
        articles.extend(valid_on_page)

        logger.info(
            "Fetched %d raw articles (%d valid); total valid so far: %d",
            len(page_articles),
            len(valid_on_page),
            len(articles),
        )
        next_url = payload.get("next_page")

    articles.sort(key=lambda a: a.get("updated_at") or "", reverse=True)
    return articles


def save_article_markdown(article: dict[str, Any], output_dir: Path) -> Path:
    """Convert an article to Markdown with metadata header and write to output_dir."""
    title = (article.get("title") or "Untitled").strip()
    html_url = (article.get("html_url") or "").strip()
    updated_at = (article.get("updated_at") or "").strip()
    body_html = article.get("body") or ""

    markdown_body = clean_html_to_markdown(body_html)
    slug = extract_slug(article)
    file_path = output_dir / f"{slug}.md"

    content = (
        f"Title: {title}\n"
        f"Article URL: {html_url}\n"
        f"Updated At: {updated_at}\n"
        f"\n---\n\n"
        f"{markdown_body}\n"
    )
    file_path.write_text(content, encoding="utf-8")
    return file_path


def run_scraper(min_articles: int = DEFAULT_MIN_ARTICLES, output_dir: Path = OUTPUT_DIR) -> int:
    """Run the full scrape-and-save pipeline and return the count of saved articles."""
    output_dir.mkdir(parents=True, exist_ok=True)
    articles = fetch_articles(min_articles=min_articles)

    saved_count = 0
    seen_paths: set[Path] = set()
    for article in articles:
        slug = extract_slug(article)
        target_path = output_dir / f"{slug}.md"
        if target_path in seen_paths:
            article_id = article.get("id", saved_count)
            article = {**article, "slug": f"{slug}-{article_id}"}
        written_path = save_article_markdown(article, output_dir)
        seen_paths.add(written_path)
        saved_count += 1

    logger.info("Successfully scraped and saved %d articles to %s", saved_count, output_dir)
    return saved_count


if __name__ == "__main__":
    total = run_scraper()
    print(f"Total articles scraped successfully: {total}")
