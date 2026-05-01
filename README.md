## AtlasKB 

AtlasKB is a full-stack knowledge management platform that lets teams ingest notes, search them in Elasticsearch, and chat with an OpenAI-powered assistant that cites the knowledge base.

---

## Feature Overview

| Area | Capabilities |
| ---- | ------------ |
| Knowledge Bases | create/list/delete |
| Document Ingestion | upload markdown/txt, CSV, DOCX, PPTX, or PDF files to auto-create KB docs |
| Document store | chat/QA turns automatically become `Q:` / `A:` documents, chunked and embedded into ES |
| Chat workspace | multi-turn chat with KB binding, rename chats, clear conversation, view referenced snippets, switch between chats. |
| QA API | retrieves vector-similar chunks and asks OpenAI for an answer, writing results back to the KB. |
| Keyword search | dedicated UI + API with highlighting—no OpenAI call, perfect for deterministic audits. |
| Auth | JWT login/registration, email-or-username login. |

---

## Architecture

```
React + Vite UI  ──────►  FastAPI backend
                         │
                         ├─ OpenAI API 
                         └─ Elasticsearch
```

---

## Getting Started

### Prerequisites

- Python 3.10+
- Node.js 18+
- Docker Desktop
- OpenAI API key

### Backend

```bash
cd knowledge-base
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # set OPENAI_API_KEY, ELASTIC_PASSWORD, ELASTICSEARCH_URL

cd deploy
docker-compose up -d             # starts Elasticsearch + Kibana
cd ..

python main.py                   # http://127.0.0.1:8000
```

Swagger UI: `http://127.0.0.1:8000/swagger-ui`

### Frontend

```bash
cd frontend
npm install
cp .env.example .env             # configure VITE_API_BASE if needed
npm run dev                      # http://127.0.0.1:5173
```
---




Enjoy shipping with AtlasKB! Contributions and ideas are always welcome.
