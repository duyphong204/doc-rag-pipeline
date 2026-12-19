"""Unit tests for Markdown chunking in src/uploader.py."""

from src.uploader import chunk_markdown


def test_chunk_markdown_splits_by_headings_and_enforces_token_overlap() -> None:
    assert chunk_markdown("   ") == []

    # Two short sections under different headings should produce 2 chunks
    short_md = "# Intro\nHello world.\n\n## Setup\nInstall the player."
    short_chunks = chunk_markdown(short_md, max_tokens=800, overlap_tokens=150)
    assert len(short_chunks) == 2
    assert short_chunks[0].startswith("# Intro")
    assert short_chunks[1].startswith("## Setup")

    # One long section (~1500 words) should split into multiple overlapping chunks
    long_words = [f"word{i}" for i in range(1500)]
    long_md = "# Long Section\n" + " ".join(long_words)
    long_chunks = chunk_markdown(long_md, max_tokens=800, overlap_tokens=150)
    assert len(long_chunks) >= 3

    # Verify overlap between consecutive chunks
    first_tail = set(long_chunks[0].split()[-30:])
    second_head = set(long_chunks[1].split()[:150])
    assert len(first_tail & second_head) > 0
