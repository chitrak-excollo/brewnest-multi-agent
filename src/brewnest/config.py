from pathlib import Path
import os

from dotenv import load_dotenv

# Project directories
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"

load_dotenv(PROJECT_ROOT / ".env")

# Policy document
POLICY_FILE_PATH = DATA_DIR / "brewnest_policy.md"

# ChromaDB configuration
_chroma_path = os.getenv("CHROMA_DB_PATH", "").strip()
CHROMA_DB_PATH = Path(_chroma_path) if _chroma_path else DATA_DIR / "chroma_db"

# Embedding configuration
EMBEDDING_MODEL = "text-embedding-3-small"

COLLECTION_NAME = f"brewnest_policy_{EMBEDDING_MODEL}"

# Text chunking configuration
CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200

PROMPTS_DIR = PROJECT_ROOT / "src" / "brewnest" / "prompts"

# MongoDB configuration
MONGODB_URI = os.getenv("MONGODB_URI")

MONGODB_APP_DB_NAME = os.getenv(
    "MONGODB_APP_DB_NAME",
    "brewnest"
)

MONGODB_DB_NAME = os.getenv(
    "MONGODB_DB_NAME",
    "brewnest_checkpointing"
)
