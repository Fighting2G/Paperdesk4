import asyncio
import hashlib
import json
import time
import uuid

import httpx

from .planner import make_plan
from .retrieval import CONNECTORS, filter_and_rank
from .search_ranking import rank_papers


async def search_events(request, store):
    started = time.perf_counter()
    yield {"type": "progress", "message": "正在整理检索计划…"}
    try:
        plan, mode, warnings = await make_plan(request)
    except ValueError as exc:
        yield {"type": "error", "message": str(exc)}
        return
    yield {"type": "plan", "plan": plan.model_dump(), "mode": mode, "warnings": warnings}
    candidates = []
    stats = []
    count = min(60, max(20, request.limit * 3))
    async with httpx.AsyncClient(timeout=18, headers={"User-Agent": "Paperdesk-Learning-Project/0.1"}) as client:
        async def one(source, query):
            key = hashlib.sha256(json.dumps(["v3", source, query, plan.model_dump(), count, request.sort], sort_keys=True).encode()).hexdigest()
            cached = store.cached(key)
            if cached is not None:
                return source, query, cached, "", True
            try:
                if source == "arxiv":
                    call = CONNECTORS[source](client, query, plan, count, sort=request.sort)
                else:
                    call = CONNECTORS[source](client, query, plan, count)
                papers = await asyncio.wait_for(call, timeout=65)
                store.cache(key, papers)
                return source, query, papers, "", False
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                reason = "访问被拒绝，请检查该来源的 API key" if status in {401, 403} else "达到限流，请稍后重试" if status == 429 else "数据源返回错误"
                return source, query, [], f"{reason}（HTTP {status}）", False
            except (httpx.TimeoutException, asyncio.TimeoutError):
                return source, query, [], "请求超时", False
            except httpx.TransportError:
                return source, query, [], "网络连接失败，请检查网络或代理", False
            except Exception:
                # 不向 UI 输出包含 URL、查询参数或密钥的原始异常。
                return source, query, [], "连接或数据解析失败", False

        requests = [(source, query) for source in request.sources for query in plan.queries]
        batches = {}
        tasks = [asyncio.create_task(one(source, query)) for source, query in requests]
        try:
            for future in asyncio.as_completed(tasks):
                source, query, papers, error, cached = await future
                batches[source, query] = papers
                stat = {"source": source, "query": query, "count": len(papers), "error": error, "cached": cached}
                stats.append(stat)
                yield {"type": "source", **stat}
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        # Merge duplicate metadata in request order, independent of response timing.
        candidates = [paper for key in requests for paper in batches[key]]
        if request.expand_search and len(candidates) < request.limit and any(not stat["error"] for stat in stats):
            parts = plan.queries[0].split()
            if len(parts) >= 3:
                query = " ".join(parts[:-1])
                yield {"type": "progress", "message": f"候选不足，补充检索一次：{query}（保留年份与排除条件）"}
                for source in dict.fromkeys(stat["source"] for stat in stats if not stat["error"]):
                    source, query, papers, error, cached = await one(source, query)
                    candidates.extend(papers)
                    stat = {"source": source, "query": query, "count": len(papers), "error": error, "cached": cached}
                    stats.append(stat)
                    yield {"type": "source", **stat}
    yield {"type": "progress", "message": "正在去重、检查年份和排除词，并整理候选论文…"}
    papers = filter_and_rank(candidates, plan, max(len(candidates), request.limit))
    if request.open_access_only:
        papers = [p for p in papers if p.open_access]
    ranking = "bm25"
    if request.sort == "newest":
        papers.sort(key=lambda p: (p.year or 0, p.score), reverse=True)
    elif request.sort == "citations":
        papers.sort(key=lambda p: (p.citation_count or 0, p.score), reverse=True)
    elif papers and request.ranking != "bm25":
        yield {"type": "progress", "message": "正在对候选论文进行本地语义排序…"}
        papers, ranking, ranking_warnings = await asyncio.to_thread(rank_papers, papers, plan.queries, request.ranking)
        warnings.extend(ranking_warnings)
    papers = papers[:request.limit]
    success = sum(not stat["error"] for stat in stats)
    if not success:
        warnings.append("本次所有数据源请求均失败，这不代表没有相关论文。")
    elif not papers:
        warnings.append("本次查询未返回满足条件的候选论文，可调整检索词后重试；不代表相关文献不存在。")
    result = {
        "id": uuid.uuid4().hex, "topic": request.topic, "request": request.model_dump(),
        "plan": plan.model_dump(), "mode": mode, "ranking": ranking, "warnings": warnings, "sources": stats,
        "papers": [p.model_dump() for p in papers], "raw_count": len(candidates),
        "duration_seconds": round(time.perf_counter() - started, 2),
        "status": "failed" if not success else "partial" if success < len(stats) else "complete",
    }
    store.save_run(result)
    yield {"type": "result", "result": result}
