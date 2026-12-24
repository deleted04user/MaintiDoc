"""Check startup dependencies without logging URLs, credentials or record contents."""
import argparse
import os
import subprocess

import httpx

from .corpus import DOCUMENT, EQUIPMENT, EXTRACTION_VERSION
from .maintenance import Maintenance
from .retrieval import FIGURES, TEXT, Index


def check(actor, web_url=None):
    statuses = {}
    index = None
    try:
        index = Index()
        entry = index.documents()[DOCUMENT]
        statuses["qdrant"] = (
            "ok" if all(index.client.collection_exists(collection) for collection in (TEXT, FIGURES))
            and entry["encoder"] == index.encoders.signature and entry.get("extraction") == EXTRACTION_VERSION
            and index._complete(entry) else "index incompatible ou incomplet (python -m maintidoc.retrieval)")
    except Exception as error:
        statuses["qdrant"] = f"indisponible ({type(error).__name__})"
    finally:
        if index is not None:
            index.client.close()
    try:
        response = httpx.get(os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/") + "/api/tags",
                             timeout=5)
        response.raise_for_status()
        models = {item["name"] for item in response.json()["models"]}
        vision = os.getenv("OLLAMA_MODEL", "qwen3-vl:2b")
        needed = {vision, os.getenv("OLLAMA_TEXT_MODEL", vision)}
        statuses["ollama"] = "ok" if needed <= models else "modèle requis absent"
    except (httpx.HTTPError, KeyError, ValueError) as error:
        statuses["ollama"] = f"indisponible ({type(error).__name__})"
    try:
        result = subprocess.run([os.getenv("TESSERACT", "tesseract"), "--list-langs"],
                                capture_output=True, text=True, check=True, timeout=10)
        languages = os.getenv("OCR_LANG", "fra+eng").split("+")
        statuses["ocr"] = "ok" if set(languages) <= set(result.stdout.splitlines()) else "langues manquantes"
    except (OSError, subprocess.SubprocessError) as error:
        statuses["ocr"] = f"indisponible ({type(error).__name__})"
    try:
        Maintenance().read(EQUIPMENT, actor, ["get_open_tickets"], role="reader")
        statuses["mcp"] = "ok"
    except (OSError, RuntimeError, ValueError, ExceptionGroup) as error:
        statuses["mcp"] = f"indisponible ({type(error).__name__})"
    if web_url:
        try:
            response = httpx.get(web_url.rstrip("/") + "/_stcore/health", timeout=5)
            response.raise_for_status()
            statuses["streamlit"] = "ok" if response.text.strip() == "ok" else "réponse inattendue"
        except httpx.HTTPError as error:
            statuses["streamlit"] = f"indisponible ({type(error).__name__})"
    return statuses


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", default="local")
    parser.add_argument("--web-url")
    args = parser.parse_args()
    results = check(f"{args.account}/readiness", args.web_url)
    for component, status in results.items():
        print(f"{component}: {status}")
    raise SystemExit(0 if all(status == "ok" for status in results.values()) else 1)
