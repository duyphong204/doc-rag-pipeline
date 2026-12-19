"""Unified Phase 3 pipeline: scrape -> delta detection -> Gemini File Search sync."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai

from src.scraper import run_scraper
from src.uploader import (
    MANIFEST_PATH,
    OUTPUT_DIR,
    STORE_DISPLAY_NAME,
    chunk_markdown,
    get_or_create_store,
    list_store_documents,
    sync_files_to_store,
)

PROJECT_ROOT = Path(__file__).resolve().parent
STATE_PATH = OUTPUT_DIR / "state.json"
UPDATED_AT_RE = re.compile(r"^Updated At:\s*(.+)$", re.MULTILINE)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


def compute_sha256(file_path: Path) -> str:
    """Compute SHA-256 hex digest for a file's UTF-8 contents."""
    return hashlib.sha256(file_path.read_bytes()).hexdigest()


def extract_updated_at(markdown_text: str) -> str:
    """Extract the 'Updated At:' metadata line from a scraped Markdown file."""
    match = UPDATED_AT_RE.search(markdown_text)
    return match.group(1).strip() if match else ""


def load_json_file(path: Path) -> dict[str, Any]:
    """Load a JSON file if it exists, returning an empty dict otherwise."""
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def classify_delta(
    local_files: list[dict[str, str]],
    prev_state: dict[str, dict[str, Any]],
    remote_docs: dict[str, str],
) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    """Classify local files into added, updated, and skipped.

    Each item in local_files must contain: slug, file, sha256, updated_at.
    If prev_state has no entry (e.g. fresh container without state.json) but
    remote_docs already contains the slug's display_name, it is treated as
    skipped to avoid duplicate uploads.
    """
    added: list[dict[str, str]] = []
    updated: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []

    for item in local_files:
        slug = item["slug"]
        prev = prev_state.get(slug)
        exists_remotely = slug in remote_docs

        if prev is not None:
            same_hash = prev.get("sha256") == item["sha256"]
            same_updated_at = prev.get("updated_at", "") == item["updated_at"]
            if same_hash and same_updated_at and (exists_remotely or not remote_docs):
                skipped.append(item)
            else:
                updated.append(item)
        elif exists_remotely:
            skipped.append(item)
        else:
            added.append(item)

    return added, updated, skipped


def build_local_inventory(output_dir: Path) -> list[dict[str, Any]]:
    """Scan output_dir/*.md and compute hash, updated_at, and chunk count."""
    inventory: list[dict[str, Any]] = []
    for path in sorted(output_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        chunks = chunk_markdown(text, max_tokens=800, overlap_tokens=150)
        inventory.append(
            {
                "slug": path.stem,
                "file": path.name,
                "path": path,
                "sha256": compute_sha256(path),
                "updated_at": extract_updated_at(text),
                "chunks": len(chunks),
            }
        )
    return inventory


def main() -> int:
    """Run one full scrape -> delta -> upload cycle and return exit code 0."""
    load_dotenv(PROJECT_ROOT / ".env")
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        logger.error("GEMINI_API_KEY is not set.")
        return 1

    logger.info("Step 1/4: Scraping OptiSigns Zendesk Help Center...")
    scraped_count = run_scraper(output_dir=OUTPUT_DIR)
    logger.info("Scraped %d articles into %s", scraped_count, OUTPUT_DIR)

    logger.info("Step 2/4: Scanning local Markdown inventory...")
    inventory = build_local_inventory(OUTPUT_DIR)

    state_data = load_json_file(STATE_PATH)
    prev_articles: dict[str, dict[str, Any]] = state_data.get("articles", {})
    manifest_data = load_json_file(MANIFEST_PATH)
    preferred_store = (
        state_data.get("file_search_store_name")
        or manifest_data.get("file_search_store_name")
    )

    logger.info("Step 3/4: Reconciling with Gemini File Search Store...")
    client = genai.Client(api_key=api_key)
    store_name = get_or_create_store(
        client,
        display_name=STORE_DISPLAY_NAME,
        preferred_store_name=preferred_store,
    )
    remote_docs = list_store_documents(client, store_name)
    logger.info("Found %d existing remote documents in %s", len(remote_docs), store_name)

    added, updated, skipped = classify_delta(inventory, prev_articles, remote_docs)
    to_upload_items = added + updated
    to_upload_paths = [item["path"] for item in to_upload_items]

    logger.info(
        "Step 4/4: Uploading delta (added=%d, updated=%d, skipped=%d)...",
        len(added),
        len(updated),
        len(skipped),
    )
    uploaded_records, failed_records = sync_files_to_store(
        client=client,
        store_name=store_name,
        files_to_upload=to_upload_paths,
        remote_docs=remote_docs,
    )
    failed_names = {f["file"] for f in failed_records}
    uploaded_by_file = {r["file"]: r for r in uploaded_records}

    new_articles_state: dict[str, dict[str, Any]] = {}
    manifest_files: list[dict[str, Any]] = []
    for item in inventory:
        file_name = item["file"]
        slug = item["slug"]
        if file_name in failed_names:
            if slug in prev_articles:
                new_articles_state[slug] = prev_articles[slug]
            continue

        remote_doc_name = (
            uploaded_by_file.get(file_name, {}).get("document_name")
            or remote_docs.get(slug)
            or prev_articles.get(slug, {}).get("document_name")
        )
        new_articles_state[slug] = {
            "file": file_name,
            "sha256": item["sha256"],
            "updated_at": item["updated_at"],
            "chunks": item["chunks"],
            "document_name": remote_doc_name,
        }
        manifest_files.append(
            {
                "file": file_name,
                "display_name": slug,
                "chunks": item["chunks"],
                "document_name": remote_doc_name,
            }
        )

    total_chunks = sum(entry["chunks"] for entry in new_articles_state.values())
    embedded_chunks_this_run = sum(
        item["chunks"] for item in to_upload_items if item["file"] not in failed_names
    )

    STATE_PATH.write_text(
        json.dumps(
            {
                "file_search_store_name": store_name,
                "articles": new_articles_state,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    MANIFEST_PATH.write_text(
        json.dumps(
            {
                "file_search_store_name": store_name,
                "store_display_name": STORE_DISPLAY_NAME,
                "total_files": len(manifest_files),
                "total_chunks": total_chunks,
                "files": manifest_files,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print(
        f"Sync summary -> added: {len(added)}, updated: {len(updated)}, "
        f"skipped: {len(skipped)}, failed: {len(failed_records)}, "
        f"chunks embedded this run: {embedded_chunks_this_run}, "
        f"total chunks in store: {total_chunks}"
    )
    return 0 if not failed_records else 1


if __name__ == "__main__":
    sys.exit(main())
