from typing import List, Dict, Any, Optional

from elasticsearch import Elasticsearch

from dao.init import get_es_client
from models.kb import KB_INDEX, KB_DOC_INDEX, KB_DOC_EMBED_INDEX


def _ensure_indices(client: Elasticsearch) -> None:
    """
    make sure kb index is created.
    use loose mapping, suitable for beginner scenarios.
    """
    # kb index
    if not client.indices.exists(index=KB_INDEX):
        client.indices.create(
            index=KB_INDEX,
            mappings={
                "properties": {
                    "uuid": {"type": "keyword"},
                    "name": {"type": "text", "fields": {"keyword": {"type": "keyword"}}},
                    "description": {"type": "text"},
                    "create_at": {"type": "long"},
                    "update_at": {"type": "long"},
                }
            },
        )

    # doc index
    if not client.indices.exists(index=KB_DOC_INDEX):
        client.indices.create(
            index=KB_DOC_INDEX,
            mappings={
                "properties": {
                    "uuid": {"type": "keyword"},
                    "kb_uuid": {"type": "keyword"},
                    "title": {"type": "text"},
                    "content": {"type": "text"},
                    "create_at": {"type": "long"},
                    "update_at": {"type": "long"},
                    "dedup_key": {"type": "keyword"},
                    "source": {"type": "keyword"},
                }
            },
        )
    else:
        # idempotent forward-migration for fields added after the index was first created
        try:
            client.indices.put_mapping(
                index=KB_DOC_INDEX,
                body={
                    "properties": {
                        "dedup_key": {"type": "keyword"},
                        "source": {"type": "keyword"},
                    }
                },
            )
        except Exception:  # pylint: disable=broad-except
            pass

    # vector index (store embeddings for server-side similarity)
    embed_properties = {
        "uuid": {"type": "keyword"},
        "kb_uuid": {"type": "keyword"},
        "doc_uuid": {"type": "keyword"},
        "chunk": {"type": "text"},
        "embedding": {
            "type": "dense_vector",
            "dims": 1536,
        },
        "create_at": {"type": "long"},
        "source": {"type": "keyword"},
        # chunk metadata (added when smart chunking landed)
        "chunk_idx": {"type": "integer"},
        "total_chunks": {"type": "integer"},
        "para_idx": {"type": "integer"},
        "token_count": {"type": "integer"},
        "doc_title": {
            "type": "text",
            "fields": {"keyword": {"type": "keyword"}},
        },
    }
    if not client.indices.exists(index=KB_DOC_EMBED_INDEX):
        client.indices.create(
            index=KB_DOC_EMBED_INDEX,
            mappings={"properties": embed_properties},
        )
    else:
        try:
            client.indices.put_mapping(
                index=KB_DOC_EMBED_INDEX,
                body={"properties": embed_properties},
            )
        except Exception:  # pylint: disable=broad-except
            pass


# ==== kb ====


def create_kb(doc: Dict[str, Any]) -> None:
    client = get_es_client()
    _ensure_indices(client)
    # refresh="wait_for" makes the new doc immediately visible to subsequent
    # searches (e.g. the frontend re-fetching the list right after create).
    client.index(index=KB_INDEX, document=doc, refresh="wait_for")


def update_kb(uuid: str, fields: Dict[str, Any], owner_uuid: Optional[str] = None) -> None:
    client = get_es_client()
    _ensure_indices(client)
    query: Dict[str, Any] = {"term": {"uuid": uuid}}
    if owner_uuid:
        query = {
            "bool": {
                "filter": [
                    {"term": {"uuid": uuid}},
                    {"term": {"owner_uuid.keyword": owner_uuid}},
                ]
            }
        }
    res = client.search(index=KB_INDEX, query=query)
    hits = res.get("hits", {}).get("hits", [])
    if not hits:
        return
    kb_id = hits[0]["_id"]
    client.update(index=KB_INDEX, id=kb_id, doc=fields, refresh="wait_for")


def delete_kb(uuid: str) -> None:
    client = get_es_client()
    _ensure_indices(client)
    # delete kb itself
    res = client.search(index=KB_INDEX, query={"term": {"uuid": uuid}})
    hits = res.get("hits", {}).get("hits", [])
    for hit in hits:
        client.delete(index=KB_INDEX, id=hit["_id"], refresh="wait_for")

    # cascade delete doc and vector;
    # delete_by_query takes `refresh=True` (boolean) instead of "wait_for".
    client.delete_by_query(
        index=KB_DOC_INDEX,
        body={"query": {"term": {"kb_uuid": uuid}}},
        refresh=True,
    )
    client.delete_by_query(
        index=KB_DOC_EMBED_INDEX,
        body={"query": {"term": {"kb_uuid": uuid}}},
        refresh=True,
    )


def list_kb(page: int, size: int, owner_uuid: str) -> Dict[str, Any]:
    client = get_es_client()
    _ensure_indices(client)
    res = client.search(
        index=KB_INDEX,
        from_=(page - 1) * size,
        size=size,
        sort=[{"create_at": {"order": "desc"}}],
        query={"term": {"owner_uuid.keyword": owner_uuid}},
    )
    total = res.get("hits", {}).get("total", {}).get("value", 0)
    items = [hit["_source"] for hit in res.get("hits", {}).get("hits", [])]
    return {"total": total, "list": items}


def get_kb(uuid: str, owner_uuid: Optional[str] = None) -> Optional[Dict[str, Any]]:
    client = get_es_client()
    _ensure_indices(client)
    query: Dict[str, Any] = {"term": {"uuid": uuid}}
    if owner_uuid:
        query = {
            "bool": {
                "filter": [
                    {"term": {"uuid": uuid}},
                    {"term": {"owner_uuid.keyword": owner_uuid}},
                ]
            }
        }
    res = client.search(index=KB_INDEX, query=query)
    hits = res.get("hits", {}).get("hits", [])
    if not hits:
        return None
    return hits[0]["_source"]


# ==== doc ====


def create_doc(doc: Dict[str, Any]) -> None:
    client = get_es_client()
    _ensure_indices(client)
    client.index(index=KB_DOC_INDEX, document=doc, refresh="wait_for")


def update_doc(uuid: str, fields: Dict[str, Any]) -> None:
    client = get_es_client()
    _ensure_indices(client)
    res = client.search(index=KB_DOC_INDEX, query={"term": {"uuid": uuid}})
    hits = res.get("hits", {}).get("hits", [])
    if not hits:
        return
    doc_id = hits[0]["_id"]
    client.update(index=KB_DOC_INDEX, id=doc_id, doc=fields, refresh="wait_for")


def delete_doc(uuid: str) -> None:
    client = get_es_client()
    _ensure_indices(client)
    res = client.search(index=KB_DOC_INDEX, query={"term": {"uuid": uuid}})
    hits = res.get("hits", {}).get("hits", [])
    for hit in hits:
        client.delete(index=KB_DOC_INDEX, id=hit["_id"], refresh="wait_for")

    client.delete_by_query(
        index=KB_DOC_EMBED_INDEX,
        body={"query": {"term": {"doc_uuid": uuid}}},
        refresh=True,
    )


def list_docs(kb_uuid: str, page: int, size: int) -> Dict[str, Any]:
    client = get_es_client()
    _ensure_indices(client)
    res = client.search(
        index=KB_DOC_INDEX,
        from_=(page - 1) * size,
        size=size,
        sort=[{"create_at": {"order": "desc"}}],
        query={"term": {"kb_uuid": kb_uuid}},
    )
    total = res.get("hits", {}).get("total", {}).get("value", 0)
    items = [hit["_source"] for hit in res.get("hits", {}).get("hits", [])]
    return {"total": total, "list": items}


def get_doc(uuid: str) -> Optional[Dict[str, Any]]:
    client = get_es_client()
    _ensure_indices(client)
    res = client.search(index=KB_DOC_INDEX, query={"term": {"uuid": uuid}})
    hits = res.get("hits", {}).get("hits", [])
    if not hits:
        return None
    return hits[0]["_source"]


def get_doc_by_dedup_key(kb_uuid: str, dedup_key: str) -> Optional[Dict[str, Any]]:
    """
    Look up an existing doc inside a KB by its deterministic dedup_key.
    Returns None if no such doc exists.
    """
    client = get_es_client()
    _ensure_indices(client)
    res = client.search(
        index=KB_DOC_INDEX,
        size=1,
        query={
            "bool": {
                "filter": [
                    {"term": {"kb_uuid": kb_uuid}},
                    {"term": {"dedup_key": dedup_key}},
                ]
            }
        },
    )
    hits = res.get("hits", {}).get("hits", [])
    if not hits:
        return None
    return hits[0]["_source"]


# ==== vector ====


def upsert_doc_embeddings(
    kb_uuid: str,
    doc_uuid: str,
    chunks_with_embeddings: List[Dict[str, Any]],
    source: Optional[str] = None,
) -> None:
    """
    write/update vector information for doc:
    - delete the existing vector corresponding to doc_uuid
    - then batch write new ones
    `source` is stored on each embedding so vector search can filter by provenance
    (e.g. exclude auto-saved Q&A from the RAG pool).
    """
    client = get_es_client()
    _ensure_indices(client)
    client.delete_by_query(
        index=KB_DOC_EMBED_INDEX,
        body={"query": {"term": {"doc_uuid": doc_uuid}}},
        refresh=True,
    )
    items = list(chunks_with_embeddings)
    last_idx = len(items) - 1
    # optional metadata fields written through 1:1 when present on the chunk
    optional_fields = (
        "chunk_idx",
        "total_chunks",
        "para_idx",
        "token_count",
        "doc_title",
    )
    for i, item in enumerate(items):
        body = {
            "uuid": item["uuid"],
            "kb_uuid": kb_uuid,
            "doc_uuid": doc_uuid,
            "chunk": item["chunk"],
            "embedding": item["embedding"],
            "create_at": item["create_at"],
        }
        if source is not None:
            body["source"] = source
        for field in optional_fields:
            if field in item and item[field] is not None:
                body[field] = item[field]
        # only wait_for on the final write to keep batch writes fast while
        # still guaranteeing the next vector search sees the new chunks.
        refresh = "wait_for" if i == last_idx else False
        client.index(index=KB_DOC_EMBED_INDEX, document=body, refresh=refresh)


def list_doc_embeddings(kb_uuid: str) -> List[Dict[str, Any]]:
    """
    get all doc vectors under a kb (simple implementation: fetch all at once, suitable for small data量）。
    """
    client = get_es_client()
    _ensure_indices(client)
    res = client.search(
        index=KB_DOC_EMBED_INDEX,
        size=1000,
        query={"term": {"kb_uuid": kb_uuid}},
    )
    hits = res.get("hits", {}).get("hits", [])
    return [hit["_source"] for hit in hits]


def search_doc_embeddings_by_vector(
    kb_uuid: str,
    query_vector: List[float],
    top_k: int = 5,
    exclude_sources: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Server-side vector similarity search using script_score cosine similarity.
    Returns top_k chunks with their scores.

    When `exclude_sources` is provided, embeddings whose `source` field matches any
    of those values are filtered out (useful to keep auto-saved Q&A out of RAG).
    Legacy embeddings without a `source` field are kept (treated as upload-source).
    """
    client = get_es_client()
    _ensure_indices(client)
    inner_query: Dict[str, Any] = {"bool": {"filter": [{"term": {"kb_uuid": kb_uuid}}]}}
    if exclude_sources:
        inner_query["bool"]["must_not"] = [
            {"terms": {"source": list(exclude_sources)}}
        ]
    response = client.search(
        index=KB_DOC_EMBED_INDEX,
        size=top_k,
        query={
            "script_score": {
                "query": inner_query,
                "script": {
                    "source": "cosineSimilarity(params.query_vector, 'embedding') + 1.0",
                    "params": {"query_vector": query_vector},
                },
            }
        },
    )
    hits = response.get("hits", {}).get("hits", [])
    results: List[Dict[str, Any]] = []
    for hit in hits:
        source = hit.get("_source", {})
        score = hit.get("_score", 0.0) - 1.0  # remove +1 offset
        source["score"] = score
        results.append(source)
    return results


def search_docs_fulltext(
    kb_uuids: List[str],
    query: str,
    top_k: int = 20,
    exclude_sources: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Keyword-based full-text search with BM25 + highlighting, scoped to a list
    of KBs (the caller is responsible for owner-checking each kb_uuid first).

    `exclude_sources` filters out docs by their `source` field (e.g. ["qa"] to
    keep auto-saved Q&A out of search results). Legacy docs without a source
    field are kept regardless, matching the chat RAG retrieval semantics.

    Returns hits with raw `source` field surfaced so the caller can render a
    "QA" badge or filter post-hoc; KB name lookup is left to the service layer.
    """
    if not kb_uuids:
        return []

    client = get_es_client()
    _ensure_indices(client)

    filters: List[Dict[str, Any]] = [{"terms": {"kb_uuid": list(kb_uuids)}}]
    bool_query: Dict[str, Any] = {
        "filter": filters,
        "must": [
            {
                "multi_match": {
                    "query": query,
                    "fields": ["title^2", "content"],
                    "type": "best_fields",
                    "fuzziness": "AUTO",
                }
            }
        ],
    }
    if exclude_sources:
        bool_query["must_not"] = [{"terms": {"source": list(exclude_sources)}}]

    search_body = {
        "size": top_k,
        "query": {"bool": bool_query},
        "highlight": {
            "pre_tags": ["<mark>"],
            "post_tags": ["</mark>"],
            "fields": {
                "content": {"fragment_size": 140, "number_of_fragments": 2},
                "title": {"number_of_fragments": 0},
            },
        },
    }

    res = client.search(index=KB_DOC_INDEX, body=search_body)
    hits = res.get("hits", {}).get("hits", [])

    results: List[Dict[str, Any]] = []
    for hit in hits:
        source = hit.get("_source", {})
        highlight = hit.get("highlight", {})
        snippet_parts = highlight.get("content") or []
        snippet = "\n".join(snippet_parts) if snippet_parts else (source.get("content", "")[:240])
        title_highlight = highlight.get("title")
        title_html = title_highlight[0] if title_highlight else None
        results.append(
            {
                "kb_uuid": source.get("kb_uuid"),
                "doc_uuid": source.get("uuid"),
                "title": source.get("title"),
                "title_html": title_html,
                "snippet": snippet,
                "score": hit.get("_score", 0.0),
                "source": source.get("source"),
                "create_at": source.get("create_at"),
                "update_at": source.get("update_at"),
            }
        )
    return results


