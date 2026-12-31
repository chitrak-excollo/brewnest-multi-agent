import os
import pytest

from unittest.mock import Mock
from langchain_core.documents import Document
from brewnest.tools import knowledge_tools


# --------------------------------------------------
# 1. Invalid query validation
# --------------------------------------------------

@pytest.mark.parametrize(
    "query",
    [None, "", "   ", 123, []]
)
def test_invalid_query(query, monkeypatch):
    mock_get_store = Mock()

    monkeypatch.setattr(
        knowledge_tools,
        "get_vector_store",
        mock_get_store
    )

    result = knowledge_tools.search_policy(query)

    assert result["success"] is False
    assert result["data"] == []
    assert result["message"] == "A valid search query is required."

    mock_get_store.assert_not_called()


# --------------------------------------------------
# 2. Invalid k value validation
# --------------------------------------------------

@pytest.mark.parametrize(
    "k",
    [0, -1, 11, True, 2.5, "4"]
)
def test_invalid_k(k, monkeypatch):
    mock_get_store = Mock()

    monkeypatch.setattr(
        knowledge_tools,
        "get_vector_store",
        mock_get_store
    )

    result = knowledge_tools.search_policy(
        "What is your refund policy?",
        k=k
    )

    assert result["success"] is False
    assert result["data"] == []

    mock_get_store.assert_not_called()


# --------------------------------------------------
# 3. Successful policy retrieval
# --------------------------------------------------

def test_successful_policy_search(monkeypatch):
    mock_store = Mock()

    document = Document(
        page_content=(
            "Refunds above ₹2,000 require human approval."
        ),
        metadata={
            "source": "brewnest_policy.md",
            "section": "Return and Refund Policy",
            "chunk_id": 20
        }
    )

    mock_store.similarity_search_with_score.return_value = [
        (document, 0.25)
    ]

    monkeypatch.setattr(
        knowledge_tools,
        "get_vector_store",
        lambda: mock_store
    )

    result = knowledge_tools.search_policy(
        "  Do refunds require approval?  "
    )

    assert result["success"] is True
    assert len(result["data"]) == 1

    assert result["data"][0]["content"] == document.page_content

    assert result["data"][0]["metadata"] == document.metadata

    assert result["data"][0]["distance_score"] == 0.25

    mock_store.similarity_search_with_score.assert_called_once_with(
        query="Do refunds require approval?",
        k=4,
        filter={
            "source": knowledge_tools.POLICY_FILE_PATH.name
        }
    )


# --------------------------------------------------
# 4. Empty search results
# --------------------------------------------------

def test_empty_search_results(monkeypatch):
    mock_store = Mock()

    mock_store.similarity_search_with_score.return_value = []

    monkeypatch.setattr(
        knowledge_tools,
        "get_vector_store",
        lambda: mock_store
    )

    result = knowledge_tools.search_policy(
        "What is your refund policy?"
    )

    assert result["success"] is False
    assert result["data"] == []
    assert result["message"] == "No policy chunks were found."


# --------------------------------------------------
# 5. Error handling
# --------------------------------------------------

def test_policy_search_error(monkeypatch):
    mock_store = Mock()

    mock_store.similarity_search_with_score.side_effect = (
        RuntimeError("Database connection failed")
    )

    monkeypatch.setattr(
        knowledge_tools,
        "get_vector_store",
        lambda: mock_store
    )

    result = knowledge_tools.search_policy(
        "What is your refund policy?"
    )

    assert result["success"] is False
    assert result["data"] == []

    assert result["message"] == (
        "Unable to search the policy knowledge base."
    )


# --------------------------------------------------
# 6. Real ChromaDB integration testing
# --------------------------------------------------

@pytest.mark.skipif(
    os.getenv("BREWNEST_RUN_LIVE_TESTS") != "1",
    reason="Live embedding API tests are disabled."
)
@pytest.mark.parametrize(
    "query, expected_keywords",
    [
        (
            "Do refunds above 2000 rupees require approval?",
            ["₹2,000", "approval"]
        ),
        (
            "What is your refund window?",
            ["seven", "days"]
        ),
        (
            "Do you offer free shipping?",
            ["₹999", "free"]
        ),
        (
            "Can I change my address after shipping?",
            ["shipped", "placed", "packed"]
        ),
        (
            "Can I pause my coffee subscription?",
            ["pause", "one or two"]
        ),
    ]
)
def test_live_policy_retrieval(query, expected_keywords):
    result = knowledge_tools.search_policy(query)

    assert result["success"] is True
    assert len(result["data"]) > 0

    assert any(
        all(
            keyword.casefold() in item["content"].casefold()
            for keyword in expected_keywords
        )
        for item in result["data"]
    ), f"Expected policy information not found for: {query}"