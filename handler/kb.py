import io
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from define import LOCAL_OWNER_UUID
from models.kb import (
    KnowledgeBaseCreate,
    KnowledgeBaseUpdate,
    KnowledgeDocumentCreate,
    KnowledgeDocumentUpdate,
    KnowledgeQARequest,
    KnowledgeQAReply,
)
from service import kb as kb_service

router = APIRouter(tags=["kb"])


# ==== Request schemas ====


class KbSearchRequest(BaseModel):
    """Cross-KB keyword search.

    - `kb_uuids` omitted/empty -> search every KB.
    - `include_qa` False (default) -> auto-saved Q&A docs (source="qa") are
      filtered out so chat by-products don't drown out real uploads.
    """

    query: str
    kb_uuids: Optional[List[str]] = None
    include_qa: bool = False
    top_k: int = 20


class ChunkPreviewRequest(BaseModel):
    """Either `text` or `doc_uuid` is required; both can be paired with
    `max_tokens` / `overlap` overrides for "what if" experimentation.
    """

    text: Optional[str] = None
    doc_uuid: Optional[str] = None
    title: Optional[str] = None
    max_tokens: Optional[int] = None
    overlap: Optional[int] = None


# ==== KB management ====
# Note: static-path routes (`/kb/list`, `/kb/search`, `/kb/chunks/preview`)
# are declared *before* `/kb/{kb_uuid}` so Starlette can't accidentally bind
# them to the path-param template. See the Apr-30 405 incident.


@router.post("/kb", summary="create kb")
async def create_kb(req: KnowledgeBaseCreate) -> Dict[str, Any]:
    kb = kb_service.create_kb_service(LOCAL_OWNER_UUID, req)
    return {"code": 200, "data": kb}


@router.get("/kb/list", summary="kb list")
async def list_kb(
    page: int = Query(1, description="current page"),
    size: int = Query(10, description="data per page"),
) -> Dict[str, Any]:
    data = kb_service.list_kb_service(LOCAL_OWNER_UUID, page, size)
    return {"code": 200, "data": data}


@router.post("/kb/search", summary="cross-KB keyword search (BM25 + highlight)")
async def kb_search(req: KbSearchRequest) -> Dict[str, Any]:
    if not (req.query or "").strip():
        raise HTTPException(
            status_code=400,
            detail={"code": 400, "msg": "query is required"},
        )
    data = kb_service.kb_search_service(
        LOCAL_OWNER_UUID,
        req.query,
        kb_uuids=req.kb_uuids,
        include_qa=req.include_qa,
        top_k=max(1, min(req.top_k, 100)),
    )
    return {"code": 200, "data": data}


@router.post("/kb/chunks/preview", summary="dry-run chunker on text or stored doc")
async def preview_chunks(req: ChunkPreviewRequest) -> Dict[str, Any]:
    if not req.text and not req.doc_uuid:
        raise HTTPException(
            status_code=400,
            detail={"code": 400, "msg": "provide `text` or `doc_uuid`"},
        )
    try:
        report = kb_service.preview_chunks_service(
            LOCAL_OWNER_UUID,
            text=req.text,
            doc_uuid=req.doc_uuid,
            title=req.title,
            max_tokens=req.max_tokens,
            overlap=req.overlap,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": 400, "msg": str(exc)})
    if report is None:
        raise HTTPException(
            status_code=404,
            detail={"code": 404, "msg": "doc not found or not owned"},
        )
    return {"code": 200, "data": report}


@router.put("/kb/{kb_uuid}", summary="update kb")
async def update_kb(kb_uuid: str, req: KnowledgeBaseUpdate) -> Dict[str, Any]:
    kb = kb_service.update_kb_service(LOCAL_OWNER_UUID, kb_uuid, req)
    if not kb:
        raise HTTPException(status_code=404, detail={"code": 404, "msg": "kb not found"})
    return {"code": 200, "data": kb}


@router.delete("/kb/{kb_uuid}", summary="delete kb")
async def delete_kb(kb_uuid: str) -> Dict[str, Any]:
    ok = kb_service.delete_kb_service(LOCAL_OWNER_UUID, kb_uuid)
    if not ok:
        raise HTTPException(status_code=404, detail={"code": 404, "msg": "kb not found"})
    return {"code": 200, "msg": "delete success"}


# ==== Doc management ====


@router.post("/kb/{kb_uuid}/doc", summary="create doc in kb")
async def create_doc(kb_uuid: str, req: KnowledgeDocumentCreate) -> Dict[str, Any]:
    doc = kb_service.create_doc_service(LOCAL_OWNER_UUID, kb_uuid, req)
    if not doc:
        raise HTTPException(status_code=404, detail={"code": 404, "msg": "kb not found"})
    return {"code": 200, "data": doc}


@router.get("/kb/{kb_uuid}/doc/list", summary="doc list in kb")
async def list_docs(
    kb_uuid: str,
    page: int = Query(1, description="current page"),
    size: int = Query(10, description="data per page"),
) -> Dict[str, Any]:
    data = kb_service.list_docs_service(LOCAL_OWNER_UUID, kb_uuid, page, size)
    return {"code": 200, "data": data}


@router.put("/kb/doc/{doc_uuid}", summary="update doc")
async def update_doc(doc_uuid: str, req: KnowledgeDocumentUpdate) -> Dict[str, Any]:
    doc = kb_service.update_doc_service(LOCAL_OWNER_UUID, doc_uuid, req)
    if not doc:
        raise HTTPException(status_code=404, detail={"code": 404, "msg": "doc not found"})
    return {"code": 200, "data": doc}


@router.delete("/kb/doc/{doc_uuid}", summary="delete doc")
async def delete_doc(doc_uuid: str) -> Dict[str, Any]:
    ok = kb_service.delete_doc_service(LOCAL_OWNER_UUID, doc_uuid)
    if not ok:
        raise HTTPException(status_code=404, detail={"code": 404, "msg": "doc not found"})
    return {"code": 200, "msg": "delete success"}


@router.post("/kb/{kb_uuid}/import", summary="bulk import docs")
async def import_docs(kb_uuid: str, file: UploadFile = File(...)) -> Dict[str, Any]:
    content = await file.read()
    try:
        summary = kb_service.import_kb_file_service(
            LOCAL_OWNER_UUID, kb_uuid, file.filename or "", content
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": 400, "msg": str(exc)})
    if not summary:
        raise HTTPException(status_code=404, detail={"code": 404, "msg": "kb not found"})
    return {"code": 200, "data": summary}


@router.get("/kb/{kb_uuid}/export", summary="export kb bundle")
async def export_kb(kb_uuid: str):
    bundle = kb_service.export_kb_service(LOCAL_OWNER_UUID, kb_uuid)
    if not bundle:
        raise HTTPException(status_code=404, detail={"code": 404, "msg": "kb not found"})
    bytes_io = io.BytesIO(bundle["content"])
    headers = {"Content-Disposition": f'attachment; filename="{bundle["filename"]}"'}
    return StreamingResponse(bytes_io, media_type="application/zip", headers=headers)


# ==== QA ====


@router.post("/kb/{kb_uuid}/qa", response_model=KnowledgeQAReply, summary="kb qa")
async def kb_qa(kb_uuid: str, req: KnowledgeQARequest) -> KnowledgeQAReply:
    result = kb_service.qa_service(LOCAL_OWNER_UUID, kb_uuid, req.question, req.top_k)
    if not result:
        raise HTTPException(status_code=404, detail={"code": 404, "msg": "kb not found"})
    return result
