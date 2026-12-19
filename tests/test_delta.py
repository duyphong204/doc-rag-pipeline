"""Unit tests for delta classification logic in main.py."""

from main import classify_delta


def test_classify_delta_added_updated_skipped_and_remote_fallback() -> None:
    local_files = [
        {"slug": "new-doc", "file": "new-doc.md", "sha256": "h_new", "updated_at": "2026-12-19T10:00:00Z"},
        {"slug": "changed-doc", "file": "changed-doc.md", "sha256": "h_v2", "updated_at": "2026-12-19T11:00:00Z"},
        {"slug": "same-doc", "file": "same-doc.md", "sha256": "h_same", "updated_at": "2026-12-18T09:00:00Z"},
        {"slug": "remote-only-state-lost", "file": "remote-only-state-lost.md", "sha256": "h_rem", "updated_at": "2026-12-17T08:00:00Z"},
    ]

    prev_state = {
        "changed-doc": {"sha256": "h_v1", "updated_at": "2026-12-18T09:00:00Z"},
        "same-doc": {"sha256": "h_same", "updated_at": "2026-12-18T09:00:00Z"},
    }

    remote_docs = {
        "changed-doc": "fileSearchStores/s/documents/changed-doc",
        "same-doc": "fileSearchStores/s/documents/same-doc",
        "remote-only-state-lost": "fileSearchStores/s/documents/remote-only-state-lost",
    }

    added, updated, skipped = classify_delta(local_files, prev_state, remote_docs)

    assert [x["slug"] for x in added] == ["new-doc"]
    assert [x["slug"] for x in updated] == ["changed-doc"]
    assert [x["slug"] for x in skipped] == ["same-doc", "remote-only-state-lost"]
