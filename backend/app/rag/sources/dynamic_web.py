import base64
import re
import uuid
import datetime
from urllib.parse import parse_qs, urljoin, urlparse
from typing import List, Dict, Any
import httpx
from bs4 import BeautifulSoup
from app.config import settings
from app.rag.vector_store import vector_store, DYNAMIC_WEB_COLLECTION
from app.rag.chunking import SemanticChunker
from app.rag.bm25_retriever import bm25_retriever
from app.rag.fusion import rerank_and_fuse, MIN_RETRIEVAL_RERANK_SCORE
from app.utils.logger import logger


def normalize_search_query(query: str) -> str:
    """Removes request-format wording while preserving the subject and constraints."""
    normalized = re.sub(
        r"^\s*(?:(?:please|can you|could you)\s+)?"
        r"(?:(?:give|show|provide|make|create)\s+(?:me\s+)?(?:a\s+)?list of|list of)\s+",
        "",
        query,
        count=1,
        flags=re.IGNORECASE
    ).strip()
    return normalized or query.strip()


class DynamicWebRetriever:
    """
    Retrieves live web information via Tavily API or DuckDuckGo/Wikipedia fallback,
    chunks content, and maintains a TTL-cached store in dynamic_web_cache.
    """
    def __init__(self):
        self.chunker = SemanticChunker(chunk_size=350, chunk_overlap=50)

    async def search_and_cache(self, query: str, max_results: int = 4) -> List[Dict[str, Any]]:
        """
        Fetches live web results, chunks them, saves to dynamic_web_cache,
        and returns the formatted evidence chunks.
        """
        # 1. Prune any expired web records first
        pruned_count = vector_store.prune_expired_web_records()
        if pruned_count:
            bm25_retriever.index_collection(DYNAMIC_WEB_COLLECTION)

        # 2. Check if we already have non-expired cached chunks for this query
        existing = self.search_cache(query, top_k=max_results)
        if any(
            chunk.get("rerank_score", 0.0) >= MIN_RETRIEVAL_RERANK_SCORE
            for chunk in existing
        ):
            logger.info(f"Using {len(existing)} cached web results for '{query}'")
            return existing

        if existing:
            collection = vector_store.get_collection(DYNAMIC_WEB_COLLECTION)
            cached = collection.get(
                where={"query": query},
                include=["metadatas"]
            )
            stale_ids = cached.get("ids", [])
            if stale_ids:
                collection.delete(ids=stale_ids)
                bm25_retriever.index_collection(DYNAMIC_WEB_COLLECTION)
                logger.info(f"Discarded irrelevant cached web results for '{query}'")

        # 3. Retrieve raw web items
        search_query = normalize_search_query(query)
        raw_items = []
        if settings.TAVILY_API_KEY and settings.TAVILY_API_KEY.strip():
            raw_items = await self._search_tavily(search_query, max_results=max_results)
            if not raw_items:
                logger.warning("Tavily returned no usable web results; trying fallback search.")

        if not raw_items:
            duckduckgo_items = await self._search_duckduckgo_fallback(
                search_query,
                max_results=max_results
            )
            if not duckduckgo_items:
                duckduckgo_items = await self._search_bing_fallback(
                    search_query,
                    max_results=max_results
                )
            wikipedia_items = await self._search_wikipedia_fallback(
                search_query,
                max_results=max_results
            )
            seen_urls = {item.get("url") for item in duckduckgo_items}
            raw_items = duckduckgo_items + [
                item for item in wikipedia_items if item.get("url") not in seen_urls
            ]

        if not raw_items:
            logger.info(f"No web results found for '{query}'")
            return []

        # 4. Chunk and save to ChromaDB cache with TTL
        now = datetime.datetime.now(datetime.timezone.utc)
        expires_at = (
            now + datetime.timedelta(hours=settings.DYNAMIC_WEB_EXPIRATION_HOURS)
        ).timestamp()
        now_iso = now.isoformat()

        all_chunks = []
        for idx, item in enumerate(raw_items):
            doc_id = f"web_{uuid.uuid4().hex[:10]}"
            domain = urlparse(item.get("url", "")).netloc or "web"
            base_meta = {
                "document_id": doc_id,
                "title": item.get("title", f"Web Search Result {idx+1}"),
                "url": item.get("url", ""),
                "domain": domain,
                "source_type": "dynamic_web",
                "crawled_at": now_iso,
                "expires_at": expires_at,
                "query": query
            }

            chunks = self.chunker.chunk_document(doc_id, item.get("content", ""), base_meta)
            all_chunks.extend(chunks[:2])
            if len(all_chunks) >= 8:
                all_chunks = all_chunks[:8]
                break

        if all_chunks:
            chunk_ids = [c["chunk_id"] for c in all_chunks]
            documents = [c["text"] for c in all_chunks]
            metadatas = [c["metadata"] for c in all_chunks]

            vector_store.add_chunks(DYNAMIC_WEB_COLLECTION, chunk_ids, documents, metadatas)
            bm25_retriever.index_collection(DYNAMIC_WEB_COLLECTION)
            import gc
            gc.collect()
            logger.info(f"Cached {len(all_chunks)} web chunks for query: '{query}' (expires {expires_at})")

        # 5. Return hybrid search from dynamic_web_cache
        return self.search_cache(query, top_k=max_results)

    def search_cache(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        """Searches only web records cached for this exact query."""
        query_filter = {"query": query}
        search_query = normalize_search_query(query)
        dense_results = vector_store.search_vector(
            DYNAMIC_WEB_COLLECTION,
            search_query,
            top_k=top_k * 2,
            where_filter=query_filter
        )
        sparse_results = bm25_retriever.search(
            DYNAMIC_WEB_COLLECTION,
            search_query,
            top_k=top_k * 2,
            metadata_filter=query_filter
        )

        return rerank_and_fuse(
            dense_results=dense_results,
            sparse_results=sparse_results,
            top_k=top_k,
            dense_weight=0.6,
            sparse_weight=0.4,
            query=search_query
        )


    async def _search_tavily(self, query: str, max_results: int = 4) -> List[Dict[str, str]]:
        """Queries Tavily Search API."""
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                res = await client.post(
                    "https://api.tavily.com/search",
                    json={
                        "api_key": settings.TAVILY_API_KEY,
                        "query": query,
                        "search_depth": "basic",
                        "include_answer": True,
                        "include_raw_content": "text",
                        "max_results": max_results
                    }
                )
                if res.status_code == 200:
                    data = res.json()
                    results = []
                    for r in data.get("results", []):
                        content = (r.get("raw_content") or r.get("content") or "").strip()
                        if not content:
                            continue
                        results.append({
                            "title": r.get("title", ""),
                            "url": r.get("url", ""),
                            "content": content[:2500]
                        })
                    logger.info(f"Tavily returned {len(results)} usable results for '{query}'")
                    return results
                else:
                    logger.warning(f"Tavily API responded with status {res.status_code}")
        except Exception as e:
            logger.warning(f"Tavily search exception: {e}")
        return []

    async def _search_duckduckgo_fallback(self, query: str, max_results: int = 4) -> List[Dict[str, str]]:
        """Queries DuckDuckGo HTML endpoint as resilient fallback."""
        try:
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
            async with httpx.AsyncClient(timeout=6.0, headers=headers) as client:
                res = await client.get(
                    "https://html.duckduckgo.com/html/",
                    params={"q": query}
                )
                if res.status_code == 200:
                    soup = BeautifulSoup(res.text, "html.parser")
                    results = []
                    for el in soup.find_all("div", class_="result__body")[:max_results]:
                        title_tag = el.select_one("a.result__a")
                        snippet_tag = el.find("a", class_="result__snippet")

                        title = title_tag.get_text(" ", strip=True) if title_tag else "Search Result"
                        snippet = snippet_tag.get_text(strip=True) if snippet_tag else ""
                        url = ""
                        if title_tag and title_tag.get("href"):
                            url = urljoin("https://duckduckgo.com", title_tag["href"])
                            parsed_url = urlparse(url)
                            redirect_target = parse_qs(parsed_url.query).get("uddg")
                            if redirect_target:
                                url = redirect_target[0]

                        if snippet:
                            results.append({
                                "title": title,
                                "url": url,
                                "content": f"{title}\n{snippet}"
                            })
                    if results:
                        return results
                else:
                    logger.warning(f"DuckDuckGo search responded with status {res.status_code}")
        except Exception as e:
            logger.warning(f"DuckDuckGo fallback search exception: {e}")
        return []

    async def _search_bing_fallback(self, query: str, max_results: int = 4) -> List[Dict[str, str]]:
        """Queries Bing HTML search when DuckDuckGo is unavailable."""
        try:
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
            async with httpx.AsyncClient(timeout=8.0, headers=headers) as client:
                res = await client.get(
                    "https://www.bing.com/search",
                    params={"q": query}
                )
                if res.status_code != 200:
                    logger.warning(f"Bing search responded with status {res.status_code}")
                    return []

                soup = BeautifulSoup(res.text, "html.parser")
                results = []
                for el in soup.select("li.b_algo")[:max_results]:
                    title_tag = el.select_one("h2 a")
                    snippet_tag = el.select_one(".b_caption p")
                    title = title_tag.get_text(" ", strip=True) if title_tag else ""
                    snippet = snippet_tag.get_text(" ", strip=True) if snippet_tag else ""
                    url = title_tag.get("href", "") if title_tag else ""

                    if url:
                        redirect = parse_qs(urlparse(url).query).get("u", [""])[0]
                        if redirect.startswith("a1"):
                            encoded_url = redirect[2:]
                            encoded_url += "=" * (-len(encoded_url) % 4)
                            try:
                                url = base64.urlsafe_b64decode(encoded_url).decode("utf-8")
                            except (ValueError, UnicodeDecodeError):
                                pass

                    if title and snippet:
                        results.append({
                            "title": title,
                            "url": url,
                            "content": f"{title}\n{snippet}"
                        })
                return results
        except Exception as e:
            logger.warning(f"Bing fallback search exception: {e}")
        return []

    async def _search_wikipedia_fallback(self, query: str, max_results: int = 3) -> List[Dict[str, str]]:
        """Searches Wikipedia and caches full plain-text page extracts."""
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                endpoint = "https://en.wikipedia.org/w/api.php"
                search_res = await client.get(endpoint, params={
                    "action": "query",
                    "list": "search",
                    "srsearch": query,
                    "srlimit": max_results,
                    "format": "json"
                })
                if search_res.status_code != 200:
                    logger.warning(
                        f"Wikipedia search responded with status {search_res.status_code}"
                    )
                    return []

                search_results = search_res.json().get("query", {}).get("search", [])[:max_results]
                titles = [item["title"] for item in search_results if item.get("title")]
                if not titles:
                    return []

                extract_res = await client.get(endpoint, params={
                    "action": "query",
                    "prop": "extracts",
                    "explaintext": 1,
                    "exchars": 12000,
                    "titles": "|".join(titles),
                    "redirects": 1,
                    "format": "json"
                })
                if extract_res.status_code != 200:
                    logger.warning(
                        f"Wikipedia page extract responded with status {extract_res.status_code}"
                    )
                    return []

                pages = extract_res.json().get("query", {}).get("pages", {})
                pages_by_title = {page.get("title"): page for page in pages.values()}
                items = []
                for title in titles:
                    page = pages_by_title.get(title, {})
                    content = page.get("extract", "").strip()
                    if content:
                        items.append({
                            "title": page.get("title", title),
                            "url": f"https://en.wikipedia.org/wiki/{page.get('title', title).replace(' ', '_')}",
                            "content": content
                        })
                return items
        except Exception as e:
            logger.warning(f"Wikipedia fallback search exception: {e}")
        return []

dynamic_web = DynamicWebRetriever()
