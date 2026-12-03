import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from paperdesk.api import create_app
from paperdesk.models import Paper, SearchInput, SearchPlan
from paperdesk.retrieval import filter_and_rank, merge_duplicates, normalize_doi, restore_abstract, search_arxiv, search_openalex
from paperdesk.service import search_events
from paperdesk.storage import Store, bibtex


def paper(**kwargs):
    return Paper(id=kwargs.pop("id", "example"), title=kwargs.pop("title", "Agent memory"), **kwargs)


def test_doi_variants_merge_and_keep_provenance():
    first = paper(id="a", doi="https://doi.org/10.1234/ABC", sources=["openalex"], source_ids=["W1"])
    second = paper(id="b", doi="doi:10.1234/abc", abstract="Evidence", sources=["arxiv"], source_ids=["arxiv:1"])
    merged = merge_duplicates([first, second])
    assert len(merged) == 1
    assert merged[0].abstract == "Evidence"
    assert merged[0].sources == ["openalex", "arxiv"]
    assert first.abstract == ""  # 不改变缓存或上游对象。


def test_conflicting_dois_are_not_collapsed_by_title():
    items = [paper(id="a", doi="10.1/a", year=2024, authors=["A"]),
             paper(id="b", doi="10.1/b", year=2024, authors=["A"])]
    assert len(merge_duplicates(items)) == 2


def test_missing_year_does_not_satisfy_year_constraint():
    plan = SearchPlan(queries=["memory"], focus="test", year_from=2023, year_to=2025, excluded_terms=["survey"])
    items = [paper(id="missing"), paper(id="old", year=2022), paper(id="ok", year=2024),
             paper(id="survey", year=2024, abstract="A survey")]
    assert [p.id for p in filter_and_rank(items, plan, 10)] == ["ok"]


def test_source_id_deduplication_and_ranking():
    plan = SearchPlan(queries=["agent memory"], focus="test")
    items = [paper(id="a", source_ids=["W1"]), paper(id="b", source_ids=["W1"]),
             paper(id="c", title="Chemistry", source_ids=["W2"])]
    result = filter_and_rank(items, plan, 10)
    assert len(result) == 2 and result[0].id == "a"


def test_abstract_restoration():
    assert restore_abstract({"memory": [1, 3], "Agent": [0], "and": [2]}) == "Agent memory and memory"
    assert restore_abstract(None) == ""
    assert normalize_doi("https://doi.org/10.1000%2FABC") == "10.1000/abc"


def test_invalid_year_range_rejected():
    with pytest.raises(ValidationError):
        SearchInput(topic="test", year_from=2025, year_to=2020)


def test_openalex_normalizes_missing_metadata():
    def handle(request):
        assert "2024-01-01" in str(request.url)
        return httpx.Response(200, json={"results": [{"id": "https://openalex.org/W1", "title": "A paper", "doi": None,
                           "primary_location": None, "abstract_inverted_index": None, "authorships": []}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            return await search_openalex(client, "test", SearchPlan(queries=["test"], focus="test", year_from=2024), 10)
    result = asyncio.run(run())
    assert result[0].doi == "" and result[0].abstract == "" and result[0].year is None


def test_arxiv_newest_sort_is_sent_to_source(monkeypatch):
    import paperdesk.retrieval as retrieval
    seen = {}

    class Response:
        text = '<feed xmlns="http://www.w3.org/2005/Atom"></feed>'

    async def fake_fetch(client, url, **kwargs):
        seen.update(kwargs["params"])
        return Response()

    monkeypatch.setattr(retrieval, "fetch", fake_fetch)
    monkeypatch.setattr(retrieval, "_arxiv_last_request", 0.0)

    async def run():
        async with httpx.AsyncClient() as client:
            return await search_arxiv(client, "traffic prediction", SearchPlan(queries=["traffic prediction"], focus="test"), 10, sort="newest")

    assert asyncio.run(run()) == []
    assert seen["sortBy"] == "submittedDate"
    assert seen["sortOrder"] == "descending"


def test_partial_source_failure_preserves_success(monkeypatch, tmp_path):
    async def ok(*args):
        return [paper(id="real", year=2024, source_ids=["W1"])]
    async def bad(*args):
        raise httpx.ConnectError("secret must not appear")
    monkeypatch.setitem(__import__("paperdesk.service", fromlist=["CONNECTORS"]).CONNECTORS, "openalex", ok)
    monkeypatch.setitem(__import__("paperdesk.service", fromlist=["CONNECTORS"]).CONNECTORS, "arxiv", bad)
    store = Store(tmp_path / "test.db")
    async def run():
        return [event async for event in search_events(SearchInput(topic="memory", keywords="memory"), store)]
    events = asyncio.run(run())
    result = events[-1]["result"]
    assert result["status"] == "partial" and len(result["papers"]) == 1
    assert "secret" not in str(result)
    assert store.get_run(result["id"])["papers"][0]["id"] == "real"


def test_all_sources_failed_is_not_empty_success(monkeypatch, tmp_path):
    calls = []

    async def bad(*args):
        calls.append(args[1])
        raise httpx.ConnectError("failure")
    monkeypatch.setitem(__import__("paperdesk.service", fromlist=["CONNECTORS"]).CONNECTORS, "openalex", bad)
    async def run():
        request = SearchInput(topic="agent memory retrieval", keywords="agent memory retrieval",
                              sources=["openalex"], expand_search=True)
        return [e async for e in search_events(request, Store(tmp_path / "db"))]
    result = asyncio.run(run())[-1]["result"]
    assert result["status"] == "failed" and result["warnings"]
    assert calls == ["agent memory retrieval"]
    assert result["sources"][0]["error"] == "网络连接失败，请检查网络或代理"


def test_semantic_ranking_runs_after_filters_and_before_limit(monkeypatch, tmp_path):
    from paperdesk import service

    async def connector(*args):
        return [
            paper(id="first", year=2024, open_access=True),
            paper(id="second", year=2025, open_access=True),
            paper(id="closed", year=2025),
            paper(id="old", year=2021, open_access=True),
        ]

    def rank(papers, queries, strategy):
        assert {item.id for item in papers} == {"first", "second"}
        assert queries == ["agent memory"] and strategy == "rerank"
        return sorted(papers, key=lambda item: item.year, reverse=True), "hybrid", ["精排不可用"]

    monkeypatch.setitem(service.CONNECTORS, "openalex", connector)
    monkeypatch.setattr(service, "rank_papers", rank)
    store = Store(tmp_path / "db")

    async def run(sort):
        request = SearchInput(topic="agent memory", keywords="agent memory", ranking="rerank",
                              year_from=2024, open_access_only=True, sources=["openalex"], limit=1, sort=sort)
        return [event async for event in service.search_events(request, store)][-1]["result"]

    result = asyncio.run(run("relevance"))
    saved = store.get_run(result["id"])
    assert saved["ranking"] == "hybrid" and "精排不可用" in saved["warnings"]
    assert [item["id"] for item in saved["papers"]] == ["second"]
    newest = asyncio.run(run("newest"))
    assert newest["ranking"] == "bm25" and "精排不可用" not in newest["warnings"]


def test_hybrid_uses_dense_results_and_falls_back_on_model_error(monkeypatch):
    from paperdesk import search_ranking

    assert search_ranking.hybrid_order([1], [0.0, 0.3, 0.9]) == [1, 2, 0]

    def unavailable(queries):
        raise RuntimeError("model missing")

    monkeypatch.setattr(search_ranking, "encode_queries", unavailable)
    papers = [paper()]
    ordered, actual, warnings = search_ranking.rank_papers(papers, ["memory"], "rerank")
    assert ordered == papers and actual == "bm25" and warnings


def test_favorites_are_persistent_and_export_escapes(tmp_path):
    store = Store(tmp_path / "db")
    store.save_run({"id": "run", "topic": "test", "papers": [paper(id="one", title="A {study} & memory", year=2024).model_dump()]})
    client = TestClient(create_app(store))
    assert client.post("/api/favorites/made-up").status_code == 404
    assert client.post("/api/favorites/one").status_code == 200
    assert client.post("/api/favorites/one").status_code == 200
    assert len(Store(tmp_path / "db").favorites()) == 1
    exported = client.get("/api/export")
    assert exported.status_code == 200 and r"\{study\} \& memory" in exported.text
    assert client.delete("/api/favorites/one").status_code == 200
    assert client.get("/api/favorites").json() == []


def test_api_validation_and_home(tmp_path):
    client = TestClient(create_app(Store(tmp_path / "db")))
    assert client.get("/").status_code == 200
    assert client.post("/api/search", json={"topic": "test", "sources": []}).status_code == 422
    assert client.get("/api/runs/not-found").status_code == 404


def test_model_plan_obeys_explicit_years(monkeypatch):
    from pydantic_ai.models.test import TestModel
    from paperdesk.planner import make_plan
    import pydantic_ai.models.openai
    for key, value in {"LLM_BASE_URL": "https://example.invalid/v1", "LLM_API_KEY": "test-only", "LLM_MODEL": "test"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(pydantic_ai.models.openai, "OpenAIChatModel", lambda *a, **kw: TestModel(custom_output_args={
        "queries": ["agent memory"], "focus": "记忆研究", "year_from": 2020, "year_to": 2026, "excluded_terms": []
    }))
    plan, mode, warnings = asyncio.run(make_plan(SearchInput(topic="长期记忆", year_from=2024, year_to=2025)))
    assert mode == "模型检索规划" and not warnings
    assert plan.queries == ["agent memory"] and plan.year_from == 2024 and plan.year_to == 2025


def test_no_model_reports_keyword_mode(monkeypatch):
    from paperdesk import config
    from paperdesk.planner import make_plan
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setattr(config, "raw", lambda: {})
    plan, mode, warnings = asyncio.run(make_plan(SearchInput(topic="长期记忆")))
    assert mode == "关键词检索" and warnings
    assert plan.queries == ["长期记忆"]


def test_local_preview_and_search_share_plan(monkeypatch, tmp_path):
    from paperdesk import local_planner, service

    monkeypatch.setenv("PAPERDESK_QWEN_MODEL", "local-model")
    monkeypatch.setenv("PAPERDESK_QWEN_ADAPTER", "local-adapter")
    monkeypatch.setattr(local_planner, "make_local_plan", lambda topic: SearchPlan(
        queries=["traffic forecasting"], focus=topic, year_from=2020, excluded_terms=["survey"],
    ))

    async def source(client, query, plan, count):
        assert query == "traffic forecasting" and plan.year_from == 2023
        return [paper(id="traffic", title="Traffic forecasting", year=2024)]

    monkeypatch.setitem(service.CONNECTORS, "openalex", source)
    store = Store(tmp_path / "db")
    client = TestClient(create_app(store))
    request = SearchInput(topic="找交通预测论文", sources=["openalex"], year_from=2023)
    preview = client.post("/api/search/preview", json=request.model_dump())
    assert preview.status_code == 200
    assert not store.runs()

    async def search():
        return [event async for event in search_events(request, store)][-1]["result"]

    result = asyncio.run(search())
    assert result["plan"] == preview.json()["plan"]
    assert result["mode"] == preview.json()["mode"] == "本地 Qwen3-1.7B（微调版）"
    assert result["papers"][0]["id"] == "traffic"

    manual = client.post("/api/search/preview", json={"topic": request.topic, "keywords": "road speed"})
    assert manual.json()["mode"] == "手动检索词"
    assert manual.json()["plan"]["queries"] == ["road speed"]
