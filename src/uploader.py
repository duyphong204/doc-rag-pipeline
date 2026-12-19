"""Upload scraped Markdown docs to a Gemini File Search Store with chunk counting."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "output"
MANIFEST_PATH = OUTPUT_DIR / "uploaded_files.json"
STORE_DISPLAY_NAME = "optisigns-docs-store"

HEADING_SPLIT_RE = re.compile(r"(?=^#{1,6}\s+)", re.MULTILINE)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


def estimate_tokens(text: str) -> int:
    """Estimate token count (~1.33 tokens per whitespace-delimited word)."""
    words = text.split()
    return max(1, int(len(words) * 1.33)) if words else 0


def chunk_markdown(
    text: str,
    max_tokens: int = 800,
    overlap_tokens: int = 150,
) -> list[str]:
    """Split Markdown by headings and enforce ~max_tokens with ~overlap_tokens."""
    if not text.strip():
        return []

    max_words = max(1, int(max_tokens / 1.33))
    overlap_words = max(0, int(overlap_tokens / 1.33))
    step_words = max(1, max_words - overlap_words)

    sections = [s.strip() for s in HEADING_SPLIT_RE.split(text) if s.strip()]
    chunks: list[str] = []

    for section in sections:
        words = section.split()
        if len(words) <= max_words:
            chunks.append(section)
            continue

        start = 0
        while start < len(words):
            end = min(start + max_words, len(words))
            chunks.append(" ".join(words[start:end]))
            if end >= len(words):
                break
            start += step_words

    return chunks


def upload_single_file(
    client: genai.Client,
    store_name: str,
    file_path: Path,
    poll_interval: float = 2.0,
) -> dict[str, Any]:
    """Chunk-count a Markdown file and upload it to the Gemini File Search Store."""
    content = file_path.read_text(encoding="utf-8")
    chunks = chunk_markdown(content, max_tokens=800, overlap_tokens=150)

    operation = client.file_search_stores.upload_to_file_search_store(
        file=str(file_path),
        file_search_store_name=store_name,
        config={
            "display_name": file_path.stem,
            "mime_type": "text/markdown",
        },
    )

    while not operation.done:
        time.sleep(poll_interval)
        operation = client.operations.get(operation)

    if getattr(operation, "error", None):
        raise RuntimeError(f"Upload failed for {file_path.name}: {operation.error}")

    document_name = None
    if getattr(operation, "response", None):
        document_name = getattr(operation.response, "document_name", None)

    return {
        "file": file_path.name,
        "display_name": file_path.stem,
        "chunks": len(chunks),
        "operation_name": operation.name,
        "document_name": document_name,
    }


def upload_all_markdown(
    output_dir: Path = OUTPUT_DIR,
    manifest_path: Path = MANIFEST_PATH,
    max_workers: int = 8,
) -> dict[str, Any]:
    """Upload all .md files in output_dir to Gemini File Search Store."""
    load_dotenv(PROJECT_ROOT / ".env")
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing in .env")

    md_files = sorted(output_dir.glob("*.md"))
    if not md_files:
        raise FileNotFoundError(f"No .md files found in {output_dir}")

    client = genai.Client(api_key=api_key)

    logger.info("Creating Gemini File Search Store '%s'...", STORE_DISPLAY_NAME)
    store = client.file_search_stores.create(
        config={"display_name": STORE_DISPLAY_NAME}
    )
    logger.info("Created store: %s", store.name)

    uploaded: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(upload_single_file, client, store.name, path): path
            for path in md_files
        }
        for idx, future in enumerate(as_completed(futures), start=1):
            path = futures[future]
            try:
                record = future.result()
                uploaded.append(record)
                if idx % 20 == 0 or idx == len(md_files):
                    logger.info("Progress: %d/%d files processed", idx, len(md_files))
            except Exception as exc:
                logger.error("Failed to upload %s: %s", path.name, exc)
                failed.append({"file": path.name, "error": str(exc)})

    uploaded.sort(key=lambda item: item["file"])
    total_chunks = sum(item["chunks"] for item in uploaded)

    manifest = {
        "file_search_store_name": store.name,
        "store_display_name": STORE_DISPLAY_NAME,
        "total_files": len(uploaded),
        "total_chunks": total_chunks,
        "failed_count": len(failed),
        "files": uploaded,
        "failed": failed,
    }
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    logger.info("Saved upload manifest to %s", manifest_path)
    print(f"Total files uploaded successfully: {len(uploaded)}/{len(md_files)}")
    print(f"Total chunks processed/embedded: {total_chunks}")
    return manifest


if __name__ == "__main__":
    upload_all_markdown()
