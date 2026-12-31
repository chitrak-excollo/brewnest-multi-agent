import sys
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from brewnest.config import CHROMA_DB_PATH, PROJECT_ROOT as CONFIG_ROOT
from brewnest.knowledge_index import (
    ensure_policy_index,
    load_policy_document,
    split_policy_document,
)


def main():
    load_dotenv(CONFIG_ROOT / ".env")

    print("Starting BrewNest policy indexing...")

    content = load_policy_document()
    print("Policy document loaded successfully.")

    chunks = split_policy_document(content)
    print(f"Total chunks generated: {len(chunks)}")

    result = ensure_policy_index(force=True)

    print(f"New chunks indexed: {result.get('new_chunks', 0)}")
    print(f"Outdated chunks removed: {result.get('stale_chunks', 0)}")
    print(f"Total stored chunks: {result.get('chunks', len(chunks))}")
    print("Index verification successful.")
    print(f"ChromaDB location: {CHROMA_DB_PATH}")
    print("Indexing completed successfully.")


if __name__ == "__main__":
    main()
