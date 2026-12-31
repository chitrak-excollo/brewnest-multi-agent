import os
import logging

from functools import lru_cache
from dotenv import load_dotenv

from langchain_openai import OpenAIEmbeddings
from langchain_chroma import Chroma

from brewnest.config import (
    PROJECT_ROOT,
    CHROMA_DB_PATH,
    EMBEDDING_MODEL,
    COLLECTION_NAME,
    POLICY_FILE_PATH,
)
from brewnest.knowledge_index import collection_is_ready, ensure_policy_index

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_vector_store() -> Chroma:
    """Connect to the existing ChromaDB vector store."""

    load_dotenv(PROJECT_ROOT / ".env")

    if not os.getenv("OPENAI_API_KEY"):
        raise ValueError("OPENAI_API_KEY is missing.")

    if not collection_is_ready():
        ensure_policy_index()

    if not CHROMA_DB_PATH.exists():
        raise FileNotFoundError(
            "ChromaDB index not found. Run build_index.py first."
        )

    embeddings = OpenAIEmbeddings(
        model=EMBEDDING_MODEL
    )

    vector_store = Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(CHROMA_DB_PATH),
        create_collection_if_not_exists=False,
    )

    return vector_store


def search_policy(query: str, k: int = 4) -> dict:
    """Retrieve relevant BrewNest policy document chunks."""

    # Validate search query
    if not isinstance(query, str) or not query.strip():
        return {
            "success": False,
            "message": "A valid search query is required.",
            "data": [],
        }

    # Validate number of results
    if type(k) is not int or not 1 <= k <= 10:
        return {
            "success": False,
            "message": "k must be an integer between 1 and 10.",
            "data": [],
        }

    try:
        # Connect to existing vector database
        vector_store = get_vector_store()

        # Perform semantic search
        results = vector_store.similarity_search_with_score(
            query=query.strip(),
            k=k,
            filter={"source": POLICY_FILE_PATH.name},
        )

        if not results:
            return {
                "success": False,
                "message": "No policy chunks were found.",
                "data": [],
            }

        # Format retrieved documents
        documents = []

        for doc, score in results:
            documents.append({
                "content": doc.page_content,
                "metadata": doc.metadata,
                "distance_score": float(score),
            })

        return {
            "success": True,
            "message": "Policy search completed successfully.",
            "data": documents,
        }

    except Exception as exc:
        logger.error(
            "Policy search failed: %s",
            type(exc).__name__,
        )

        return {
            "success": False,
            "message": "Unable to search the policy knowledge base.",
            "data": [],
        }
