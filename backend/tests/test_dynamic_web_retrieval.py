import base64
import datetime
from types import SimpleNamespace

import pytest

from app.rag.hybrid_retriever import HybridRetriever
from app.rag.evidence_scorer import evidence_scorer
from app.rag.sources.dynamic_web import DynamicWebRetriever, normalize_search_query
from app.rag.sources import dynamic_web as dynamic_web_module
from app.rag.vector_store import vector_store
from app.services.synthesizer import SynthesizerService


def test_default_sources_include_live_web_for_general_queries():
    sources = HybridRetriever().detect_sources("us presidents since 2000")

    assert "dynamic_web" in sources


def test_normalize_search_query_removes_leading_list_intent_only():
    assert normalize_search_query(
        "List of United States presidents from 2000 to present"
    ) == "United States presidents from 2000 to present"
    assert normalize_search_query(
        "Could you give me a list of U.S. presidents since 2000?"
    ) == "U.S. presidents since 2000?"
    assert normalize_search_query("Python list methods") == "Python list methods"


def test_model_relevance_is_based_on_dynamic_web_evidence_similarity():
    evidence = [
        {
            "citation_id": "[1]",
            "source_type": "dynamic_web",
            "title": "Presidential terms",
            "text": (
                "George W. Bush served as president from 2001 to 2009. "
                "Barack Obama served as president from 2009 to 2017."
            )
        },
        {
            "citation_id": "[2]",
            "source_type": "general",
            "title": "Presidential office",
            "text": (
                "The United States president is head of the executive branch "
                "and serves a four-year term."
            )
        }
    ]

    evidence_matched = evidence_scorer.evaluate_response(
        query="US presidents since 2000",
        response_text=(
            "George W. Bush served as president from 2001 to 2009. "
            "Barack Obama served as president from 2009 to 2017."
        ),
        model_name="model-evidence",
        response_id="evidence",
        evidence_chunks=evidence
    )
    only_general_match = evidence_scorer.evaluate_response(
        query="US presidents since 2000",
        response_text=(
            "The United States president is head of the executive branch "
            "and serves a four-year term."
        ),
        model_name="model-general",
        response_id="general",
        evidence_chunks=evidence
    )

    assert (
        evidence_matched["breakdown"]["relevance"]
        > only_general_match["breakdown"]["relevance"]
    )


@pytest.mark.asyncio
async def test_tavily_ingestion_prefers_extracted_page_text(monkeypatch):
    request = {}

    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "results": [{
                    "title": "Presidents",
                    "url": "https://example.com/presidents",
                    "content": "Short search snippet",
                    "raw_content": "Full extracted page text"
                }]
            }

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, json):
            request.update(json)
            return FakeResponse()

    monkeypatch.setattr(dynamic_web_module.settings, "TAVILY_API_KEY", "test-key")
    monkeypatch.setattr("app.rag.sources.dynamic_web.httpx.AsyncClient", FakeClient)
    results = await DynamicWebRetriever()._search_tavily(
        "U.S. presidents since 2000",
        max_results=3
    )

    assert request["query"] == "U.S. presidents since 2000"
    assert request["include_raw_content"] == "text"
    assert results[0]["content"] == "Full extracted page text"


@pytest.mark.asyncio
async def test_hybrid_retrieval_filters_unrelated_chunks(monkeypatch):
    retriever = HybridRetriever()
    chunks = [
        {
            "chunk_id": "unrelated",
            "text": "Government services and travel information.",
            "metadata": {"title": "USAGov"},
            "rerank_score": 0.26,
            "final_score": 0.70
        },
        {
            "chunk_id": "relevant",
            "text": "List of U.S. presidents since 2000 and their terms.",
            "metadata": {"title": "Presidents since 2000"},
            "rerank_score": 0.91,
            "final_score": 0.60
        }
    ]

    monkeypatch.setattr(
        "app.rag.hybrid_retriever.general_kb.search",
        lambda *args: []
    )
    monkeypatch.setattr(
        "app.rag.hybrid_retriever.academic_kb.search",
        lambda *args: []
    )

    async def fake_web_search(query, max_results):
        return chunks

    monkeypatch.setattr(
        "app.rag.hybrid_retriever.dynamic_web.search_and_cache",
        fake_web_search
    )
    monkeypatch.setattr(
        "app.rag.hybrid_retriever.rerank_and_fuse",
        lambda **kwargs: chunks
    )

    evidence = await retriever.retrieve_evidence(
        query="us presidents since 2000",
        sources=["general", "academic", "dynamic_web"],
        top_k=2
    )

    assert len(evidence) == 1
    assert evidence[0]["title"] == "Presidents since 2000"
    assert evidence[0]["relevance_score"] == 0.91


@pytest.mark.asyncio
async def test_duckduckgo_results_extract_title_url_and_query(monkeypatch):
    query = "us presidents since 2000"
    html = """
    <div class="result__body">
      <h2><a class="result__a"
        href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fen.wikipedia.org%2Fwiki%2FPresidents">
        Presidents</a></h2>
      <a class="result__snippet">List of presidents since 2000.</a>
    </div>
    """
    requested = {}

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, params):
            requested.update(params)
            return SimpleNamespace(status_code=200, text=html)

    monkeypatch.setattr("app.rag.sources.dynamic_web.httpx.AsyncClient", FakeClient)
    results = await DynamicWebRetriever()._search_duckduckgo_fallback(query, max_results=1)

    assert requested["q"] == query
    assert results == [{
        "title": "Presidents",
        "url": "https://en.wikipedia.org/wiki/Presidents",
        "content": "Presidents\nList of presidents since 2000."
    }]


@pytest.mark.asyncio
async def test_bing_fallback_extracts_search_snippet_and_destination(monkeypatch):
    destination = "https://en.wikipedia.org/wiki/President_of_the_United_States"
    encoded_url = base64.urlsafe_b64encode(destination.encode()).decode().rstrip("=")
    html = f"""
    <li class="b_algo">
      <h2><a href="https://www.bing.com/ck/a?u=a1{encoded_url}">
        President of the United States</a></h2>
      <div class="b_caption"><p>List of recent presidents and terms.</p></div>
    </li>
    """

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, params):
            return SimpleNamespace(status_code=200, text=html)

    monkeypatch.setattr("app.rag.sources.dynamic_web.httpx.AsyncClient", FakeClient)
    results = await DynamicWebRetriever()._search_bing_fallback(
        "us presidents since 2000",
        max_results=1
    )

    assert results == [{
        "title": "President of the United States",
        "url": destination,
        "content": "President of the United States\nList of recent presidents and terms."
    }]


@pytest.mark.asyncio
async def test_wikipedia_fallback_returns_full_page_extract(monkeypatch):
    responses = [
        {
            "query": {
                "search": [{"title": "Presidents of the United States"}]
            }
        },
        {
            "query": {
                "pages": {
                    "1": {
                        "title": "Presidents of the United States",
                        "extract": "Full page extract about U.S. presidents."
                    }
                }
            }
        }
    ]

    class FakeResponse:
        status_code = 200

        def __init__(self, payload):
            self.payload = payload

        def json(self):
            return self.payload

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, params):
            return FakeResponse(responses.pop(0))

    monkeypatch.setattr("app.rag.sources.dynamic_web.httpx.AsyncClient", FakeClient)
    results = await DynamicWebRetriever()._search_wikipedia_fallback(
        "us presidents since 2000",
        max_results=1
    )

    assert len(results) == 1
    assert "Full page extract" in results[0]["content"]
    assert results[0]["url"] == (
        "https://en.wikipedia.org/wiki/Presidents_of_the_United_States"
    )


def test_dynamic_web_cache_search_is_scoped_to_exact_query(monkeypatch):
    requested = {}

    def fake_vector_search(*args, **kwargs):
        requested["vector_filter"] = kwargs.get("where_filter")
        return []

    def fake_bm25_search(*args, **kwargs):
        requested["bm25_filter"] = kwargs.get("metadata_filter")
        return []

    monkeypatch.setattr(
        "app.rag.sources.dynamic_web.vector_store.search_vector",
        fake_vector_search
    )
    monkeypatch.setattr(
        "app.rag.sources.dynamic_web.bm25_retriever.search",
        fake_bm25_search
    )
    monkeypatch.setattr(
        "app.rag.sources.dynamic_web.rerank_and_fuse",
        lambda **kwargs: []
    )

    DynamicWebRetriever().search_cache("us presidents since 2000")

    assert requested["vector_filter"] == {"query": "us presidents since 2000"}
    assert requested["bm25_filter"] == {"query": "us presidents since 2000"}


def test_expired_web_records_are_pruned_from_numeric_and_legacy_timestamps(monkeypatch):
    now = datetime.datetime.now(datetime.timezone.utc)
    records = [
        ("expired_numeric", {"expires_at": now.timestamp() - 10}),
        ("expired_legacy", {
            "expires_at": (now - datetime.timedelta(seconds=10)).isoformat()
        }),
        ("valid", {"expires_at": now.timestamp() + 3600})
    ]
    deleted = []

    class FakeCollection:
        def count(self):
            return len(records)

        def get(self, include, limit, offset):
            batch = records[offset:offset + limit]
            return {
                "ids": [record_id for record_id, _ in batch],
                "metadatas": [metadata for _, metadata in batch]
            }

        def delete(self, ids):
            deleted.extend(ids)

    monkeypatch.setattr(
        vector_store,
        "get_collection",
        lambda collection_name: FakeCollection()
    )

    pruned = vector_store.prune_expired_web_records()

    assert pruned == 2
    assert set(deleted) == {"expired_numeric", "expired_legacy"}


@pytest.mark.asyncio
async def test_live_results_are_chunked_and_indexed(monkeypatch):
    retriever = DynamicWebRetriever()
    stored = {}
    cached = [{
        "citation_id": "[1]",
        "title": "Presidents",
        "text": "Retrieved web text",
        "url": "https://example.com/presidents",
        "source_type": "dynamic_web"
    }]
    cache_calls = 0

    class FakeChunker:
        def chunk_document(self, document_id, text, metadata):
            return [{
                "chunk_id": f"{document_id}_0",
                "text": text,
                "metadata": metadata
            }]

    async def fake_duckduckgo(query, max_results):
        return [{
            "title": "Presidents",
            "url": "https://example.com/presidents",
            "content": "Retrieved web text"
        }]

    async def fake_wikipedia(query, max_results):
        return []

    def fake_search_cache(query, top_k):
        nonlocal cache_calls
        cache_calls += 1
        return [] if cache_calls == 1 else cached

    def fake_add_chunks(collection, ids, documents, metadatas):
        stored.update(collection=collection, documents=documents, metadatas=metadatas)

    monkeypatch.setattr(dynamic_web_module.settings, "TAVILY_API_KEY", "")
    monkeypatch.setattr(dynamic_web_module.vector_store, "prune_expired_web_records", lambda: 0)
    monkeypatch.setattr(dynamic_web_module.vector_store, "add_chunks", fake_add_chunks)
    monkeypatch.setattr(dynamic_web_module.bm25_retriever, "index_collection", lambda collection: 1)
    monkeypatch.setattr(retriever, "chunker", FakeChunker())
    monkeypatch.setattr(retriever, "search_cache", fake_search_cache)
    monkeypatch.setattr(retriever, "_search_duckduckgo_fallback", fake_duckduckgo)
    monkeypatch.setattr(retriever, "_search_wikipedia_fallback", fake_wikipedia)

    results = await retriever.search_and_cache("us presidents since 2000")

    assert results == cached
    assert stored["collection"] == "dynamic_web_cache"
    assert stored["documents"] == ["Retrieved web text"]
    assert stored["metadatas"][0]["query"] == "us presidents since 2000"
    assert stored["metadatas"][0]["url"] == "https://example.com/presidents"
    assert isinstance(stored["metadatas"][0]["expires_at"], float)


@pytest.mark.asyncio
async def test_irrelevant_cached_results_are_replaced_with_normalized_search(monkeypatch):
    retriever = DynamicWebRetriever()
    stale_ids = []
    search_calls = 0
    requested_queries = []
    cached_results = [
        {"rerank_score": 0.2, "chunk_id": "irrelevant"}
    ]
    fresh_results = [
        {"rerank_score": 0.9, "chunk_id": "presidents"}
    ]

    class FakeCollection:
        def get(self, where, include):
            assert where == {
                "query": "List of United States presidents from 2000 to present"
            }
            return {"ids": ["irrelevant"], "metadatas": [{}]}

        def delete(self, ids):
            stale_ids.extend(ids)

    class FakeChunker:
        def chunk_document(self, document_id, text, metadata):
            return [{
                "chunk_id": f"{document_id}_0",
                "text": text,
                "metadata": metadata
            }]

    def fake_search_cache(query, top_k):
        nonlocal search_calls
        search_calls += 1
        return cached_results if search_calls == 1 else fresh_results

    async def fake_duckduckgo(query, max_results):
        requested_queries.append(query)
        return [{
            "title": "Presidents",
            "url": "https://example.com/presidents",
            "content": "List of U.S. presidents and their terms."
        }]

    async def fake_wikipedia(query, max_results):
        return []

    monkeypatch.setattr(dynamic_web_module.settings, "TAVILY_API_KEY", "")
    monkeypatch.setattr(dynamic_web_module.vector_store, "prune_expired_web_records", lambda: 0)
    monkeypatch.setattr(
        dynamic_web_module.vector_store,
        "get_collection",
        lambda collection_name: FakeCollection()
    )
    monkeypatch.setattr(dynamic_web_module.vector_store, "add_chunks", lambda *args: 1)
    monkeypatch.setattr(dynamic_web_module.bm25_retriever, "index_collection", lambda collection: 1)
    monkeypatch.setattr(retriever, "chunker", FakeChunker())
    monkeypatch.setattr(retriever, "search_cache", fake_search_cache)
    monkeypatch.setattr(retriever, "_search_duckduckgo_fallback", fake_duckduckgo)
    monkeypatch.setattr(retriever, "_search_wikipedia_fallback", fake_wikipedia)

    results = await retriever.search_and_cache(
        "List of United States presidents from 2000 to present"
    )

    assert stale_ids == ["irrelevant"]
    assert requested_queries == ["United States presidents from 2000 to present"]
    assert results == fresh_results


@pytest.mark.asyncio
async def test_offline_synthesis_uses_retrieved_evidence_not_canned_answer():
    service = SynthesizerService(
        SimpleNamespace(calculate_cost=lambda *args: 0.0)
    )
    evidence = [{
        "citation_id": "[1]",
        "title": "Presidents since 2000",
        "text": "The presidents serving since 2000 include George W. Bush, Barack Obama, Donald Trump, and Joe Biden.",
        "url": "https://example.com/presidents",
        "source_type": "dynamic_web"
    }]

    result = await service._fallback_synthesis(
        query_id=1,
        query="us presidents since 2000",
        structured_context="Retrieved evidence context",
        synthesis_model="test-model",
        start_time=0.0,
        evidence_chunks=evidence
    )

    assert "George W. Bush, Barack Obama, Donald Trump, and Joe Biden" in result.final_response
    assert "Synthesized Technical Analysis" not in result.final_response
    assert result.citations == evidence


@pytest.mark.asyncio
async def test_offline_synthesis_does_not_invent_an_answer_without_evidence():
    service = SynthesizerService(
        SimpleNamespace(calculate_cost=lambda *args: 0.0)
    )

    result = await service._fallback_synthesis(
        query_id=1,
        query="us presidents since 2000",
        structured_context="No retrieved evidence",
        synthesis_model="test-model",
        start_time=0.0
    )

    assert "couldn't retrieve supporting sources" in result.final_response
    assert "foundational computer science" not in result.final_response
