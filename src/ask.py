"""Quick CLI test script to query OptiBot using the uploaded Gemini File Search Store."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = PROJECT_ROOT / "output" / "uploaded_files.json"
DEFAULT_MODEL = "gemini-2.5-flash"

SYSTEM_PROMPT = (
    "You are OptiBot, the customer-support bot for OptiSigns.com.\n"
    "Tone: helpful, factual, concise.\n"
    "Only answer using the uploaded docs.\n"
    "Max 5 bullet points; else link to the doc.\n"
    'Cite up to 3 "Article URL:" lines per reply.'
)


def ask_optibot(question: str, model: str = DEFAULT_MODEL) -> str:
    """Query OptiBot via Gemini Interactions API with File Search enabled."""
    load_dotenv(PROJECT_ROOT / ".env")
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing in .env")

    if not MANIFEST_PATH.exists():
        raise FileNotFoundError(
            f"Manifest not found at {MANIFEST_PATH}. Run src/uploader.py first."
        )

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    store_name = manifest.get("file_search_store_name")
    if not store_name:
        raise ValueError("file_search_store_name missing in uploaded_files.json")

    client = genai.Client(api_key=api_key)
    interaction = client.interactions.create(
        model=model,
        input=question,
        system_instruction=SYSTEM_PROMPT,
        tools=[
            {
                "type": "file_search",
                "file_search_store_names": [store_name],
            }
        ],
    )

    output_parts: list[str] = []
    for step in getattr(interaction, "steps", []) or []:
        if getattr(step, "type", None) == "model_output":
            for block in getattr(step, "content", []) or []:
                if getattr(block, "type", None) == "text" and getattr(block, "text", None):
                    output_parts.append(block.text)

    if not output_parts and getattr(interaction, "outputs", None):
        for out in interaction.outputs:
            if getattr(out, "text", None):
                output_parts.append(out.text)

    return "\n".join(output_parts).strip()


if __name__ == "__main__":
    query = " ".join(sys.argv[1:]).strip() or "How do I add a YouTube video?"
    print(f"Question: {query}\n")
    answer = ask_optibot(query)
    print(answer)
