import asyncio
from pathlib import Path

from .documents import download_pdf, parse_document
from .evidence import answer_question, index_vectors
from .llm import ModelUnavailable
from .models import QuestionInput, SearchInput
from .research import make_report
from .service import search_events


class JobManager:
    def __init__(self, store):
        self.store, self.tasks = store, {}
        self.gate = asyncio.Semaphore(3)

    def submit(self, kind, payload):
        if sum(not task.done() for task in self.tasks.values()) >= 12:
            raise ValueError("任务队列已满，请等待正在运行的任务完成")
        if kind == "ingest":
            for key, task in self.tasks.items():
                other = self.store.job(key)
                if not task.done() and other["kind"] == "ingest" and other["payload"].get("paper_id") == payload.get("paper_id"):
                    raise ValueError("这篇论文已有全文处理任务，请等待完成后再导入或重建索引")
        job = self.store.create_job(kind,payload)
        self.launch(job["id"])
        return job

    def launch(self, job_id):
        if job_id in self.tasks and not self.tasks[job_id].done():
            raise ValueError("任务正在执行")
        if sum(not task.done() for task in self.tasks.values()) >= 12:
            raise ValueError("任务队列已满，请稍后继续")
        job = self.store.job(job_id)
        if job["kind"] == "ingest":
            for key, active in self.tasks.items():
                other = self.store.job(key)
                if key != job_id and not active.done() and other["kind"] == "ingest" and other["payload"].get("paper_id") == job["payload"].get("paper_id"):
                    raise ValueError("这篇论文已有全文处理任务")
        self.store.update_job(job_id,status="queued",error="")
        task = asyncio.create_task(self.run(job_id))
        self.tasks[job_id] = task
        task.add_done_callback(lambda done: self.tasks.pop(job_id,None))

    async def cancel(self, job_id):
        task = self.tasks.get(job_id)
        if task:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        self.store.update_job(job_id,status="cancelled",error="用户取消，已保存的阶段结果仍可继续")

    async def close(self):
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)

    async def run(self, job_id):
        emit = lambda event: self.store.event(job_id,event)
        try:
            async with self.gate:
                job = self.store.job(job_id)
                payload = job["payload"]
                self.store.update_job(job_id,status="running")
                emit({"type":"progress","message":"任务开始"})
                if job["kind"] == "search":
                    result = None
                    async for event in search_events(SearchInput.model_validate(payload),self.store):
                        emit(event)
                        if event["type"] == "error":
                            raise ValueError(event["message"])
                        if event["type"] == "result":
                            result = event["result"]
                    if result is None:
                        raise ValueError("检索未返回结果")
                    if result["status"] == "failed":
                        self.store.update_job(job_id,status="failed",result=result,error="所有来源请求失败，可检查网络或来源密钥后重试")
                        return
                elif job["kind"] == "ingest":
                    paper = self.store.paper(payload["paper_id"])
                    if not paper:
                        raise ValueError("论文不存在")
                    checkpoint = job["checkpoint"] or {}
                    if not checkpoint.get("parsed"):
                        path = Path(payload["path"])
                        if payload.get("download") and not path.exists():
                            emit({"type":"progress","message":"正在获取开放全文"})
                            await download_pdf(payload["url"],path)
                        emit({"type":"progress","message":"提取正文并保留页码"})
                        metadata, chunks = await asyncio.to_thread(parse_document,path,paper["id"],payload["filename"],allow_image_only=True)
                        self.store.save_document(paper["id"],metadata,chunks)
                        checkpoint["parsed"] = True
                        self.store.update_job(job_id,checkpoint=checkpoint)
                    document = self.store.paper(paper['id'])['document']
                    emit({"type":"progress","message":document.get('warning') or "正文已入库，检查可选向量索引"})
                    try:
                        vector_result = {"indexed":0,"mode":"image_only"} if document.get('status') == 'image_only' else await index_vectors(self.store,paper["id"])
                    except Exception as exc:
                        raise ModelUnavailable("正文已保存，向量索引未完成。检查嵌入模型配置后可继续；当前已能使用关键词检索") from exc
                    result = {"paper_id":paper["id"],"document":self.store.paper(paper["id"])["document"],"index":vector_result}
                elif job["kind"] == "question":
                    emit({"type":"progress","message":"检索原文证据并组织回答"})
                    result = await answer_question(self.store,QuestionInput.model_validate(payload))
                    self.store.add_conversation(payload["paper_ids"][0],result)
                elif job["kind"] == "report":
                    result = await make_report(self.store,payload,job["checkpoint"],
                        lambda checkpoint: self.store.update_job(job_id,checkpoint=checkpoint),emit)
                else:
                    raise ValueError("未知任务类型")
                self.store.update_job(job_id,status="completed",result=result)
                emit({"type":"done","message":"任务完成"})
        except asyncio.CancelledError:
            self.store.update_job(job_id,status="interrupted",error="任务已中断，阶段结果已保存")
            raise
        except ModelUnavailable as exc:
            self.store.update_job(job_id,status="waiting_resource",error=str(exc))
            emit({"type":"error","message":str(exc)})
        except ValueError as exc:
            self.store.update_job(job_id,status="failed",error=str(exc)[:500])
            emit({"type":"error","message":str(exc)[:500]})
        except Exception:
            self.store.update_job(job_id,status="failed",error="任务失败，请检查网络、文档格式或模型配置后重试")
            emit({"type":"error","message":"任务未完成，已保留可恢复的阶段结果"})
