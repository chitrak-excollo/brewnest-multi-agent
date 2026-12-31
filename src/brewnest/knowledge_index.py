"""Build and verify the BrewNest policy ChromaDB index.

Indexing is incremental: existing chunk IDs are kept, new chunks are added,
and stale chunks are removed. Embeddings are generated only for new chunks.
"""

from __future__ import annotations

import hashlib
import json
import os

from langchain_chroma import Chroma
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import (
    MarkdownHeaderTextSplitter,
    RecursiveCharacterTextSplitter,
)

from brewnest.config import (
    CHROMA_DB_PATH,
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    COLLECTION_NAME,
    EMBEDDING_MODEL,
    POLICY_FILE_PATH,
)


def load_policy_document() -> str:
    if not POLICY_FILE_PATH.exists():
        raise FileNotFoundError(
            f"Policy file not found: {POLICY_FILE_PATH}"
        )

    content = POLICY_FILE_PATH.read_text(
        encoding="utf-8"
    )

    if not content.strip():
        raise ValueError("Policy document is empty.")

    return content


def split_policy_document(content: str):
    markdown_splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=[
            ("#", "title"),
            ("##", "section"),
            ("###", "subsection"),
        ],
        strip_headers=False,
    )

    sections = markdown_splitter.split_text(content)

    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
    )

    chunks = text_splitter.split_documents(sections)

    for index, chunk in enumerate(chunks):
        chunk.metadata["source"] = POLICY_FILE_PATH.name
        chunk.metadata["chunk_id"] = index + 1

    return chunks


def generate_chunk_id(chunk) -> str:
    payload = json.dumps(
        {
            "content": chunk.page_content,
            "metadata": chunk.metadata,
        },
        sort_keys=True,
        ensure_ascii=False,
    )

    return hashlib.sha256(
        payload.encode("utf-8")
    ).hexdigest()


def _open_vector_store(*, create: bool) -> Chroma:
    if not os.getenv("OPENAI_API_KEY"):
        raise ValueError("OPENAI_API_KEY is missing.")

    embeddings = OpenAIEmbeddings(
        model=EMBEDDING_MODEL
    )

    return Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(CHROMA_DB_PATH),
        create_collection_if_not_exists=create,
    )


def store_chunks(chunks):
    if not chunks:
        raise ValueError("No chunks were generated.")

    CHROMA_DB_PATH.mkdir(parents=True, exist_ok=True)
    vector_store = _open_vector_store(create=True)

    existing_ids = set(
        vector_store.get(
            where={"source": POLICY_FILE_PATH.name},
            include=[],
        )["ids"]
    )

    chunk_ids = [
        generate_chunk_id(chunk)
        for chunk in chunks
    ]

    new_chunks = []
    new_ids = []

    for chunk, chunk_id in zip(chunks, chunk_ids):
        if chunk_id not in existing_ids:
            new_chunks.append(chunk)
            new_ids.append(chunk_id)

    if new_chunks:
        vector_store.add_documents(
            documents=new_chunks,
            ids=new_ids,
        )

    stale_ids = existing_ids - set(chunk_ids)

    if stale_ids:
        vector_store.delete(
            ids=list(stale_ids)
        )

    return vector_store, len(new_chunks), len(stale_ids)


def verify_index(vector_store, expected_count: int) -> None:
    records = vector_store.get(
        where={"source": POLICY_FILE_PATH.name}
    )

    stored_count = len(records["ids"])

    if stored_count != expected_count:
        raise RuntimeError(
            f"Expected {expected_count} chunks, "
            f"but found {stored_count}."
        )


def collection_is_ready() -> bool:
    """Return True when a persisted policy collection already has chunks."""
    if not CHROMA_DB_PATH.exists():
        return False

    try:
        vector_store = _open_vector_store(create=False)
        records = vector_store.get(
            where={"source": POLICY_FILE_PATH.name},
            include=[],
        )
        return bool(records.get("ids"))
    except Exception:
        return False


def ensure_policy_index(*, force: bool = False) -> dict:
    """Ensure the policy index exists without rebuilding on every request."""
    if not force and collection_is_ready():
        return {
            "ok": True,
            "rebuilt": False,
            "path": str(CHROMA_DB_PATH),
        }

    content = load_policy_document()
    chunks = split_policy_document(content)
    vector_store, new_count, stale_count = store_chunks(chunks)
    verify_index(vector_store, expected_count=len(chunks))
    return {
        "ok": True,
        "rebuilt": True,
        "path": str(CHROMA_DB_PATH),
        "chunks": len(chunks),
        "new_chunks": new_count,
        "stale_chunks": stale_count,
    }
