import asyncio
import json
import mimetypes
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, UploadFile, File, Form, Request
from fastapi.responses import FileResponse, Response, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel

from . import config, local_planner
from .documents import MAX_BYTES
from .jobs import JobManager
from .llm import generation_mode, structured, ModelUnavailable
from .models import EvidenceAnswer, SearchInput, Paper, PaperMeta, QuestionInput, ReportInput, TextImport
from .planner import make_plan, model_configured
from .retrieval import stable_id
from .service import search_events
from .storage import Store, bibtex
from .tools_api import tools_router

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
# Windows registry may map .js to text/plain; nosniff then correctly blocks it.
mimetypes.init()
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")


def public_object(value):
    if isinstance(value, dict):
        return {key: public_object(val) for key, val in value.items() if key not in {"path", "vector", "profile"}}
    if isinstance(value, list):
        return [public_object(item) for item in value]
    return value


def create_app(store=None):
    store = store or Store(os.getenv("PAPERDESK_DB") or ROOT / "data" / "paperdesk.sqlite3")
    manager = JobManager(store)

    @asynccontextmanager
    async def lifespan(app):
        store.recover_jobs()
        yield
        await manager.close()

    app = FastAPI(title="Paperdesk", version="0.3.0", lifespan=lifespan)
    app.include_router(tools_router(store))
    app.state.store, app.state.manager = store, manager
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "::1", "testserver"])

    @app.middleware("http")
    async def local_requests(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and origin and urlparse(origin).netloc != request.url.netloc:
            return JSONResponse({"detail": "只接受当前本地工作区的操作"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

    def require_paper(key):
        paper = store.paper(key)
        if not paper:
            raise HTTPException(404, "论文不存在")
        return paper

    def require_job(key):
        job = store.job(key)
        if not job:
            raise HTTPException(404, "任务不存在")
        return job

    def submit(kind, payload):
        try:
            return public_object(manager.submit(kind, payload))
        except ValueError as exc:
            raise HTTPException(409, str(exc))

    @app.get("/")
    def index():
        return FileResponse(ROOT / "static" / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/status")
    def status():
        return {"model_configured": model_configured(), "version": "0.3.0", "library_count": len(store.favorites())}

    def model_settings():
        mode = generation_mode()
        return {**config.public(), "GENERATION_MODE": mode, "local_generation": mode == "local",
                "local_model_available": local_planner.available()}

    @app.get("/api/settings")
    def settings():
        return model_settings()

    @app.put("/api/settings")
    async def save_settings(updates: dict[str, str]):
        current_mode = generation_mode()
        requested_mode = updates.get("GENERATION_MODE", current_mode).strip()
        if requested_mode == "local" and current_mode != "local" and not local_planner.available():
            raise HTTPException(422, "找不到本地 Qwen 模型或适配器，请先准备模型文件。")
        generation_changed = requested_mode != current_mode or any(
            val.strip() != config.value(key)
            for key, val in updates.items()
            if key in config.GENERATION_FIELDS - {"GENERATION_MODE"} and (val.strip() or key not in config.SECRETS)
        )
        if generation_changed and any(
            not task.done() and store.job(key)["kind"] in {"question", "report", "ingest"}
            for key, task in manager.tasks.items()
        ):
            raise HTTPException(409, "有问答、调研或全文处理任务正在执行，请等待完成后再保存模型配置。")
        try:
            config.save(updates)
            return model_settings()
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.post("/api/settings/test")
    async def test_settings():
        class Ping(BaseModel):
            ok: bool
        try:
            if generation_mode() == "local":
                result, usage = await structured(
                    EvidenceAnswer, "根据证据回答问题。",
                    json.dumps({"question": "测试值是什么？", "evidence": [
                        {"id": "ping", "paper_id": "ping", "title": "连接测试",
                         "basis": "fulltext", "text": "测试值为 42。"}
                    ]}, ensure_ascii=False),
                )
                return {"ok": any("42" in claim.text and "ping" in claim.evidence_ids
                                  for claim in result.claims), "usage": usage}
            result, usage = await structured(Ping, "连通性测试，请返回ok=true", "ping", timeout=20)
            write_model = config.value("WRITE_MODEL") or config.value("LLM_MODEL")
            if result.ok and write_model != usage["model"]:
                try:
                    write_result, write_usage = await structured(
                        Ping, "连通性测试，请返回ok=true", "ping", stage="WRITE", timeout=20,
                    )
                except ModelUnavailable as exc:
                    raise ModelUnavailable("报告写作模型测试失败。"+str(exc)) from exc
                return {"ok": write_result.ok, "usage": usage, "write_usage": write_usage}
            return {"ok": result.ok, "usage": usage}
        except ModelUnavailable as exc:
            raise HTTPException(422, str(exc))

    @app.post("/api/jobs/search", status_code=202)
    async def search_job(request: SearchInput):
        return submit("search", request.model_dump())

    @app.post("/api/search/preview")
    async def preview_search(request: SearchInput):
        try:
            plan, mode, warnings = await make_plan(request)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"plan": plan.model_dump(), "mode": mode, "warnings": warnings}

    @app.post("/api/jobs/question", status_code=202)
    async def question_job(request: QuestionInput):
        for key in request.paper_ids:
            require_paper(key)
        return submit("question", request.model_dump())

    @app.post("/api/jobs/report", status_code=202)
    async def report_job(request: ReportInput):
        for key in request.paper_ids:
            require_paper(key)
        return submit("report", request.model_dump())

    @app.get("/api/jobs")
    def jobs():
        return public_object(store.job_summaries())

    @app.get("/api/jobs/{key}")
    def job(key: str, after: int = 0):
        return {"job": public_object(require_job(key)), "events": store.events(key, after)}

    @app.get("/api/jobs/{key}/events")
    async def job_stream(key: str, after: int = 0):
        require_job(key)
        async def events():
            cursor = after
            while True:
                for event in store.events(key, cursor):
                    cursor = event["seq"]
                    yield f"id: {cursor}\ndata: {json.dumps(public_object(event),ensure_ascii=False)}\n\n"
                current = store.job(key)
                if current["status"] not in {"queued", "running"}:
                    yield "event: finished\ndata: " + json.dumps(public_object(current),ensure_ascii=False) + "\n\n"
                    break
                yield ": heartbeat\n\n"
                await asyncio.sleep(1)
        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control":"no-cache"})

    @app.post("/api/jobs/{key}/cancel")
    async def cancel(key: str):
        job = require_job(key)
        if job["status"] not in {"running", "queued"}:
            raise HTTPException(409,"任务已结束")
        await manager.cancel(key)
        return public_object(store.job(key))

    @app.post("/api/jobs/{key}/resume")
    async def resume(key: str):
        job = require_job(key)
        if job["status"] not in {"interrupted", "failed", "cancelled", "waiting_resource"}:
            raise HTTPException(409,"只有未完成的任务可以继续")
        try:
            manager.launch(key)
        except ValueError as exc:
            raise HTTPException(409,str(exc))
        return public_object(store.job(key))

    @app.post("/api/jobs/{key}/rerun", status_code=202)
    async def rerun(key: str):
        job = require_job(key)
        if job["status"] != "completed" or job["kind"] not in {"question", "report"}:
            raise HTTPException(409, "仅已完成的问答或报告可以重新运行")
        model = QuestionInput if job["kind"] == "question" else ReportInput
        request = model.model_validate(job["payload"])
        for paper_id in request.paper_ids:
            require_paper(paper_id)
        return submit(job["kind"], request.model_dump())

    @app.get("/api/jobs/{key}/export")
    def export_report(key: str):
        job = require_job(key)
        if job["kind"] != "report" or not job.get("result"):
            raise HTTPException(404,"报告尚未完成")
        return Response(job["result"]["markdown"],media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition":'attachment; filename="paperdesk-report.md"'})

    @app.get("/api/papers/{key}")
    def paper(key: str):
        return public_object(require_paper(key))

    @app.patch("/api/papers/{key}/meta")
    def update_meta(key: str, meta: PaperMeta):
        require_paper(key)
        try:
            return public_object(store.update_meta(key,meta.model_dump()))
        except ValueError as exc:
            raise HTTPException(422,str(exc))

    @app.get("/api/papers/{key}/chunks")
    def chunks(key: str):
        require_paper(key)
        return public_object(store.chunks([key]))

    @app.get("/api/papers/{key}/conversations")
    def conversations(key: str):
        require_paper(key)
        return store.conversations(key)

    @app.get("/api/papers/{key}/file")
    def document_file(key: str):
        paper = require_paper(key)
        doc = paper.get("document")
        if not doc or not Path(doc["path"]).is_file():
            raise HTTPException(404,"全文文件不存在")
        media = "application/pdf" if doc["filename"].lower().endswith(".pdf") else "text/plain; charset=utf-8"
        return FileResponse(doc["path"],media_type=media,headers={"Content-Security-Policy":"sandbox"})

    def import_path(suffix):
        folder = store.path.parent / "documents"
        folder.mkdir(exist_ok=True)
        return folder / (uuid.uuid4().hex+suffix)

    @app.post("/api/import/pdf", status_code=202)
    async def import_pdf(file: UploadFile = File(...), paper_id: str = Form(""), title: str = Form("")):
        if not (file.filename or "").lower().endswith(".pdf"):
            raise HTTPException(422,"请上传 PDF 文件")
        content = await file.read(MAX_BYTES+1)
        await file.close()
        if len(content)>MAX_BYTES or not content.startswith(b"%PDF-"):
            raise HTTPException(422,"文件必须是小于20 MB的有效PDF")
        path = import_path(".pdf")
        if paper_id:
            paper = require_paper(paper_id)
        else:
            paper = store.put_paper(Paper(id=stable_id("local:"+uuid.uuid4().hex),title=(title or Path(file.filename).stem)[:500],sources=["local"],source_ids=[]))
        path.write_bytes(content)
        store.favorite(paper["id"])
        return submit("ingest",{"paper_id":paper["id"],"path":str(path),"filename":Path(file.filename).name})

    @app.post("/api/import/text", status_code=202)
    async def import_text(request: TextImport):
        paper = require_paper(request.paper_id) if request.paper_id else store.put_paper(Paper(
            id=stable_id("local:"+uuid.uuid4().hex),title=request.title,sources=["local"]))
        path = import_path(".txt")
        path.write_text(request.text,encoding="utf-8")
        store.favorite(paper["id"])
        return submit("ingest",{"paper_id":paper["id"],"path":str(path),"filename":request.title+".txt"})

    @app.post("/api/papers/{key}/download", status_code=202)
    async def download(key: str):
        paper = require_paper(key)
        url = paper.get("pdf_url") or ("https://arxiv.org/pdf/"+paper["arxiv_id"] if paper.get("arxiv_id") else "")
        if not url:
            raise HTTPException(422,"来源未提供开放全文链接，请手动导入")
        return submit("ingest",{"paper_id":key,"path":str(import_path(".pdf")),"filename":key+".pdf","url":url,"download":True})

    @app.get("/api/collections")
    def collections():
        return store.collections()

    @app.post("/api/papers/{key}/reindex", status_code=202)
    async def reindex(key: str):
        doc = require_paper(key).get("document")
        if not doc:
            raise HTTPException(422, "请先导入全文")
        job = submit("ingest", {"paper_id": key, "filename": doc["filename"]})
        store.update_job(job["id"], checkpoint={"parsed": True})
        return public_object(store.job(job["id"]))

    @app.post("/api/collections")
    def add_collection(payload: dict[str,str]):
        try:
            return store.add_collection(payload.get("name",""))
        except ValueError as exc:
            raise HTTPException(422,str(exc))

    @app.get("/api/runs")
    def runs():
        return store.runs()

    @app.get("/api/runs/{run_id}")
    def run(run_id: str):
        result = store.get_run(run_id)
        if result is None:
            raise HTTPException(404, "检索记录不存在")
        result["papers"] = [store.enrich(p) for p in result["papers"]]
        return public_object(result)

    @app.get("/api/favorites")
    def favorites():
        return public_object(store.favorites())

    @app.post("/api/favorites/{paper_id}")
    def favorite(paper_id: str):
        try:
            store.favorite(paper_id)
        except KeyError:
            raise HTTPException(404, "只能收藏已有检索记录中的论文")
        return {"ok": True}

    @app.delete("/api/favorites/{paper_id}")
    def unfavorite(paper_id: str):
        store.unfavorite(paper_id)
        return {"ok": True}

    @app.get("/api/export")
    def export(format: str = "bib", ids: str = ""):
        papers = [require_paper(key) for key in ids.split(",")[:100] if key] if ids else store.favorites()
        if format == "json":
            content = json.dumps(public_object(papers),ensure_ascii=False,indent=2)
        elif format == "ris":
            content = "\n\n".join("TY  - GEN\nTI  - "+p["title"].replace("\n"," ")+"\n"+"\n".join("AU  - "+a.replace("\n"," ") for a in p["authors"])+f"\nPY  - {p.get('year') or ''}\nDO  - {p.get('doi') or ''}\nUR  - {p.get('url') or ''}\nER  -" for p in papers)
        elif format == "bib":
            content = bibtex(papers)
        else:
            raise HTTPException(422,"不支持的导出格式")
        return Response(content,media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition":f'attachment; filename="paperdesk-library.{format}"'})

    @app.post("/api/search")
    async def search(request: SearchInput):
        async def generate():
            async for event in search_events(request,store):
                yield "data: "+json.dumps(event,ensure_ascii=False)+"\n\n"
        return StreamingResponse(generate(),media_type="text/event-stream")

    return app


app = create_app()
