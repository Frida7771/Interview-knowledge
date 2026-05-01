from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from handler.kb import router as kb_router
from handler.chat import router as chat_router

app = FastAPI(
    title="KnowledgeBase",
    version="24.1.0",
    description="personal knowledge base (single-user, local mode)",
    docs_url="/swagger-ui",
    redoc_url="/redoc",
    openapi_url="/api-docs/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(kb_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
