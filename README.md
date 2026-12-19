# Doc RAG Pipeline

## 1. Overview
Automated Retrieval-Augmented Generation (RAG) ingestion pipeline that scrapes **100 Help Center articles** via the Zendesk API into clean Markdown, chunks and indexes them **100% programmatically** via the `google-genai` Python SDK into a **Google Gemini File Search Store** (no manual UI uploads), performs **delta synchronization** (`added` / `updated` / `skipped`), and runs as a containerized daily job.

## 2. Setup
```bash
git clone https://github.com/duyphong204/doc-rag-pipeline.git
cd doc-rag-pipeline

python -m venv .venv
# Windows: .venv\Scripts\activate | Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

cp .env.sample .env
# Edit .env and set GEMINI_API_KEY=<your_key>
```

## 3. How to Run Locally
- **Run full sync pipeline:**
  ```bash
  python main.py
  ```
- **Query the Assistant:**
  ```bash
  python src/ask.py "How do I add a YouTube video?"
  ```
- **Run Unit Tests:**
  ```bash
  pytest
  ```
- **Run with Docker (single-run, exits 0):**
  ```bash
  docker build -t doc-rag-pipeline .
  docker run --rm -e GEMINI_API_KEY=<your_key> doc-rag-pipeline
  ```

## 4. Chunking & Delta Strategy
- **Chunking (`src/uploader.py` — `chunk_markdown`):** Splits each Markdown file by headings (`^#{1,6}\s+`). Sections exceeding **800 tokens** (~600 words) are further divided with a **150-token overlap** (~112 words) to preserve context across boundaries. Across the initial **100 files**, this produces **813 chunks**.
- **Delta Detection (`main.py` — `classify_delta`):** Computes a **SHA-256** content hash and extracts the `Updated At:` metadata for each local `.md` file, comparing against `output/state.json`. It also queries the Gemini File Search Store (`list_store_documents`) by `display_name` so stateless containers without `state.json` never upload duplicates. Only `added` and `updated` files are uploaded (with outdated remote documents deleted first); unchanged files are `skipped`, and a final summary logs `added`, `updated`, `skipped`, and embedded chunk counts.

## 5. Daily Job Deployment & Logs
- **Schedule:** Automated daily via GitHub Actions ([`.github/workflows/daily-sync.yml`](.github/workflows/daily-sync.yml)) on `cron: '0 2 * * *'` (02:00 UTC daily, plus `workflow_dispatch`), building and running the Docker container.
- **Latest Successful Run:** [GitHub Actions Run #50507486810](https://github.com/duyphong204/doc-rag-pipeline/actions/runs/50507486810/job/155844631313)

## 6. Assistant Sanity Check
Querying `"How do I add a YouTube video?"` returns up to 5 concise bullet points grounded in the uploaded docs with `Article URL:` citations:

![Assistant Sanity Check](docs/screenshot.png)
