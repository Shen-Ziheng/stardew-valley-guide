from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictInt

from backend.app.config import ALLOW_WRITES, DATA_DIR, FRONTEND_DIR, INDEX_DIR, ROOT
from backend.app.corpus import Corpus
from backend.app.datasets import DatasetStore
from backend.app.evaluations import EvaluationService
from backend.app.search import SearchEngine, SearchUnavailable


class ReviewRequest(BaseModel):
    grades: dict[str, StrictInt]
    reviewer: str = Field(min_length=2, max_length=100)
    human_confirmed: bool


class RunRequest(BaseModel):
    dataset_id: Literal["starter"] = "starter"
    cutoff: Literal[5, 10] = 10
    split: Literal["dev", "test", "all"] = "test"


def create_app(data_dir=DATA_DIR, index_dir=INDEX_DIR, allow_writes=ALLOW_WRITES, engine_factory=SearchEngine,
               query_path=ROOT / "evaluation" / "questions.json"):
    @asynccontextmanager
    async def lifespan(app):
        app.state.startup_error = None
        try:
            app.state.corpus = Corpus(data_dir)
            app.state.engine = engine_factory(app.state.corpus, index_dir)
        except Exception as error:
            app.state.startup_error = str(error)
            app.state.corpus = None
            app.state.engine = None
        app.state.datasets = DatasetStore(data_dir, query_path)
        app.state.evaluations = EvaluationService(data_dir, app.state.engine, app.state.datasets)
        yield
        app.state.evaluations.executor.shutdown(wait=True)
        if app.state.engine:
            app.state.engine.close()

    app = FastAPI(title="Stardew Guide", version="1.0.0", lifespan=lifespan)

    def engine():
        value = app.state.engine
        if value is None or not value.ready:
            raise SearchUnavailable(app.state.startup_error or (value.error if value else "Index unavailable"))
        return value

    def writable(request: Request):
        if not allow_writes:
            raise HTTPException(403, "This instance is read-only")
        # A custom header plus no cross-origin CORS support prevents browser form-based CSRF.
        if request.headers.get("x-stardew-action") != "local-review":
            raise HTTPException(403, "This action requires the local review header")
        origin = request.headers.get("origin")
        if origin and origin not in (str(request.base_url).rstrip("/"), "http://127.0.0.1:5173", "http://localhost:5173"):
            raise HTTPException(403, "Cross-origin writes are disabled")

    @app.exception_handler(SearchUnavailable)
    async def unavailable(request, error):
        return JSONResponse(status_code=503, content={"detail": str(error)})

    @app.exception_handler(ValueError)
    async def invalid(request, error):
        return JSONResponse(status_code=400, content={"detail": str(error)})

    @app.exception_handler(KeyError)
    async def missing(request, error):
        return JSONResponse(status_code=404, content={"detail": str(error).strip("'")})

    @app.get("/api/health")
    def health():
        value = app.state.engine
        ready = bool(value and value.ready)
        return {"status": "ready" if ready else "unavailable", "ready": ready,
                "error": app.state.startup_error or (value.error if value else None),
                "engine": "Anserini / Lucene BM25 via Pyserini", "index_id": value.manifest.get("index_id") if value else None,
                "writes_enabled": allow_writes}

    @app.get("/api/corpus")
    def corpus():
        value = app.state.corpus
        return value.summary() if value else {"document_count": 0, "categories": {}, "corpus_sha256": None, "sources": [], "created_at": None, "game_versions": []}

    @app.get("/api/search")
    def search(q: str = Query(min_length=1, max_length=500), method: Literal["bm25", "expanded"] = "expanded",
               category: Literal["all", "crops", "fishing", "bundles", "gifts"] = "all",
               page: int = Query(default=1, ge=1), page_size: int = Query(default=10, ge=1, le=50)):
        return engine().search(q, method, category, page, page_size)

    @app.get("/api/compare")
    def compare(q: str = Query(min_length=1, max_length=500), category: Literal["all", "crops", "fishing", "bundles", "gifts"] = "all"):
        value = engine()
        return {"query": q, "bm25": value.search(q, "bm25", category), "expanded": value.search(q, "expanded", category),
                "index_id": value.manifest["index_id"]}

    @app.get("/api/documents/{document_id}")
    def document(document_id: str):
        doc = engine().corpus.get(document_id)
        if not doc:
            raise KeyError("Document not found")
        return doc

    @app.get("/api/datasets")
    def datasets():
        return [app.state.datasets.summary()]

    @app.get("/api/datasets/starter/export")
    def export_dataset():
        return JSONResponse(app.state.datasets.export(), headers={"Content-Disposition": 'attachment; filename="stardew-dataset.json"'})

    @app.post("/api/datasets/starter/questions/{qid}/candidates", dependencies=[Depends(writable)])
    def candidates(qid: str):
        return app.state.datasets.candidates(qid, engine())

    @app.post("/api/datasets/starter/questions/{qid}/review", dependencies=[Depends(writable)])
    def review(qid: str, body: ReviewRequest):
        if not body.human_confirmed:
            raise ValueError("Human review confirmation is required; automated labels are not accepted")
        engine()
        return app.state.datasets.review(qid, body.grades, body.reviewer)

    @app.post("/api/datasets/starter/freeze", dependencies=[Depends(writable)])
    def freeze():
        return app.state.datasets.freeze(engine())

    @app.post("/api/datasets/starter/new-version", dependencies=[Depends(writable)])
    def new_version():
        if app.state.evaluations.running:
            raise ValueError("Wait for the active evaluation to finish")
        return app.state.datasets.new_version()

    @app.get("/api/evaluations")
    def evaluations():
        return app.state.evaluations.list()

    @app.post("/api/evaluations", dependencies=[Depends(writable)], status_code=202)
    def start(body: RunRequest):
        engine()
        return app.state.evaluations.start(body.cutoff, body.split)

    @app.get("/api/evaluations/{run_id}/export")
    def export_run(run_id: str):
        return Response(app.state.evaluations.archive(run_id), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="stardew-evaluation-{run_id}.zip"'})

    @app.get("/api/evaluations/{run_id}")
    def run(run_id: str):
        return app.state.evaluations.get(run_id)

    if FRONTEND_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIR / "assets"), name="assets")
        if (FRONTEND_DIR / "fonts").is_dir():
            app.mount("/fonts", StaticFiles(directory=FRONTEND_DIR / "fonts"), name="fonts")

        @app.get("/")
        def index():
            return FileResponse(FRONTEND_DIR / "index.html", headers={"Cache-Control": "no-cache"})

        @app.get("/sprout.svg")
        def favicon():
            return FileResponse(FRONTEND_DIR / "sprout.svg")

        @app.get("/valley-header.webp")
        def landscape():
            return FileResponse(FRONTEND_DIR / "valley-header.webp")

    return app


app = create_app()
