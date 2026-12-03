"""来源连接器、严格过滤、跨来源合并和可解释的基线排序。"""
import asyncio
import hashlib
import os
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from urllib.parse import unquote, urlparse

import httpx

from .models import Paper, SearchPlan
from . import config

_arxiv_lock = asyncio.Lock()
_arxiv_last_request = 0.0


def normalize_doi(value: str) -> str:
    value = unquote(value or "").strip().lower()
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value).strip()


def safe_url(value: str) -> str:
    parsed = urlparse(value or "")
    return value if parsed.scheme in {"http", "https"} and parsed.hostname else ""


def stable_id(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def restore_abstract(index) -> str:
    if not isinstance(index, dict):
        return ""
    words = [(pos, word) for word, positions in index.items() for pos in positions if isinstance(pos, int)]
    return " ".join(word for _, word in sorted(words))


async def fetch(client: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
    for attempt in range(3):
        try:
            response = await client.get(url, **kwargs)
            if response.status_code in {429, 502, 503, 504} and attempt < 2:
                try:
                    delay = min(8, max(3.1 if "arxiv.org" in url else 1, float(response.headers.get("Retry-After", 2 ** attempt))))
                except ValueError:
                    delay = 2 ** attempt
                await asyncio.sleep(delay)
                continue
            response.raise_for_status()
            return response
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt == 2:
                raise
            await asyncio.sleep(max(3.1 if "arxiv.org" in url else 1, 2 ** attempt))
    raise RuntimeError("请求未完成")


async def search_openalex(client, query, plan, count):
    params = {"search": query, "per-page": count}
    filters = []
    if plan.year_from:
        filters.append(f"from_publication_date:{plan.year_from}-01-01")
    if plan.year_to:
        filters.append(f"to_publication_date:{plan.year_to}-12-31")
    if filters:
        params["filter"] = ",".join(filters)
    key = config.value("OPENALEX_API_KEY")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    response = await fetch(client, "https://api.openalex.org/works", params=params, headers=headers)
    papers = []
    for item in response.json().get("results", []):
        if not item.get("title") or not item.get("id"):
            continue
        location = item.get("primary_location") or {}
        oa_location = item.get("best_oa_location") or {}
        doi = normalize_doi(item.get("doi", ""))
        papers.append(Paper(
            id=stable_id(item["id"]), title=item["title"], doi=doi,
            authors=[a["author"].get("display_name", "") for a in item.get("authorships", []) if a.get("author")],
            year=item.get("publication_year"), abstract=restore_abstract(item.get("abstract_inverted_index")),
            url=safe_url(location.get("landing_page_url") or item["id"]),
            venue=(location.get("source") or {}).get("display_name") or "",
            pdf_url=safe_url(oa_location.get("pdf_url") or location.get("pdf_url") or ""),
            open_access=bool((item.get("open_access") or {}).get("is_oa")),
            citation_count=item.get("cited_by_count"), publication_type=item.get("type") or "",
            sources=["openalex"], source_ids=[item["id"]],
        ))
    return papers


async def search_arxiv(client, query, plan, count, sort="relevance"):
    global _arxiv_last_request
    # 在整个本地进程内串行请求 arXiv，并保证查询之间留出间隔。
    terms = re.findall(r"[\w-]+", query, flags=re.UNICODE)[:20]
    expression = " AND ".join(f'all:"{term}"' for term in terms)
    if not expression:
        return []
    if plan.year_from or plan.year_to:
        expression += f" AND submittedDate:[{plan.year_from or 1900}01010000 TO {plan.year_to or 2100}12312359]"
    async with _arxiv_lock:
        await asyncio.sleep(max(0, 3.1 - (time.monotonic() - _arxiv_last_request)))
        try:
            response = await fetch(client, "https://export.arxiv.org/api/query", params={
                "search_query": expression, "start": 0, "max_results": count,
                "sortBy": "submittedDate" if sort == "newest" else "relevance",
                "sortOrder": "descending",
            })
        finally:
            _arxiv_last_request = time.monotonic()
    return parse_arxiv(response.text)


async def lookup_arxiv(client, identifier):
    global _arxiv_last_request
    async with _arxiv_lock:
        await asyncio.sleep(max(0, 3.1 - (time.monotonic() - _arxiv_last_request)))
        try:
            response = await fetch(client, "https://export.arxiv.org/api/query", params={"id_list": identifier})
        finally:
            _arxiv_last_request = time.monotonic()
    papers = parse_arxiv(response.text)
    return papers[0] if papers else None


def parse_arxiv(xml):
    ns = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    papers = []
    for entry in ET.fromstring(xml).findall("a:entry", ns):
        get = lambda path: " ".join((entry.findtext(path, default="", namespaces=ns)).split())
        url = get("a:id")
        if not url or "/abs/" not in url:
            continue
        paper_id = re.sub(r"v\d+$", "", url.split("/abs/")[-1])
        date = get("a:published")
        papers.append(Paper(
            id=stable_id("arxiv:" + paper_id), arxiv_id=paper_id, title=get("a:title"),
            abstract=get("a:summary"), year=int(date[:4]) if date[:4].isdigit() else None,
            authors=[a.findtext("a:name", default="", namespaces=ns) for a in entry.findall("a:author", ns)],
            doi=normalize_doi(get("x:doi")), url=safe_url(url), venue=get("x:journal_ref") or "arXiv 预印本",
            pdf_url="https://arxiv.org/pdf/" + paper_id, open_access=True, publication_type="preprint",
            sources=["arxiv"], source_ids=[url],
        ))
    return papers


async def search_semantic_scholar(client, query, plan, count):
    params = {"query": query, "limit": count, "fields": "title,authors,year,abstract,url,venue,externalIds,openAccessPdf,citationCount,publicationTypes,isOpenAccess"}
    if plan.year_from or plan.year_to:
        params["year"] = f"{plan.year_from or ''}-{plan.year_to or ''}"
    key = config.value("SEMANTIC_SCHOLAR_API_KEY")
    response = await fetch(client, "https://api.semanticscholar.org/graph/v1/paper/search", params=params,
                           headers={"x-api-key": key} if key else {})
    papers = []
    for item in response.json().get("data", []):
        if not item.get("paperId") or not item.get("title"):
            continue
        external = item.get("externalIds") or {}
        papers.append(Paper(
            id=stable_id("s2:" + item["paperId"]), title=item["title"],
            authors=[a.get("name", "") for a in item.get("authors", [])], year=item.get("year"),
            abstract=item.get("abstract") or "", doi=normalize_doi(external.get("DOI", "")),
            arxiv_id=external.get("ArXiv") or "", url=safe_url(item.get("url") or ""),
            venue=item.get("venue") or "", sources=["semantic_scholar"], source_ids=[item["paperId"]],
            pdf_url=safe_url((item.get("openAccessPdf") or {}).get("url") or ""),
            open_access=bool(item.get("isOpenAccess")), citation_count=item.get("citationCount"),
            publication_type=", ".join(item.get("publicationTypes") or []),
        ))
    return papers


CONNECTORS = {"openalex": search_openalex, "arxiv": search_arxiv, "semantic_scholar": search_semantic_scholar}


def normalized_title(title):
    return re.sub(r"[^\w]", "", unicodedata.normalize("NFKC", title).casefold())


def merge_duplicates(papers: list[Paper]) -> list[Paper]:
    result = []
    for paper in papers:
        paper = paper.model_copy(deep=True)
        paper.doi = normalize_doi(paper.doi)
        match = None
        for existing in result:
            same_identifier = ((paper.doi and paper.doi == existing.doi) or
                               (paper.arxiv_id and paper.arxiv_id == existing.arxiv_id) or
                               bool(set(paper.source_ids) & set(existing.source_ids)))
            # 两个不同 DOI 可能是不同版本，不能仅凭相似标题自动合并。
            conflicting_doi = paper.doi and existing.doi and paper.doi != existing.doi
            same_bibliography = (normalized_title(paper.title) == normalized_title(existing.title)
                                 and paper.year is not None and paper.year == existing.year
                                 and paper.authors and existing.authors
                                 and paper.authors[0].casefold() == existing.authors[0].casefold())
            if same_identifier or (same_bibliography and not conflicting_doi):
                match = existing
                break
        if match is None:
            result.append(paper)
        else:
            match.sources = list(dict.fromkeys([*match.sources, *paper.sources]))
            match.source_ids = list(dict.fromkeys([*match.source_ids, *paper.source_ids]))
            match.open_access = match.open_access or paper.open_access
            counts = [n for n in (match.citation_count, paper.citation_count) if n is not None]
            match.citation_count = max(counts) if counts else None
            for field in ("doi", "arxiv_id", "abstract", "venue", "url", "pdf_url", "publication_type"):
                if not getattr(match, field):
                    setattr(match, field, getattr(paper, field))
    return result


def filter_and_rank(papers, plan, limit):
    from .evidence import bm25
    stop = {"the", "and", "for", "with", "of", "in", "on", "a", "an", "to"}
    terms = set(re.findall(r"[\w-]+", " ".join(plan.queries).casefold())) - stop
    results = []
    unique = merge_duplicates(papers)
    relevance = bm25(" ".join(plan.queries), [lexical_text(p) for p in unique])
    for index, paper in enumerate(unique):
        # 指定年份时，年份缺失的记录不能被当作满足约束。
        if (plan.year_from or plan.year_to) and paper.year is None:
            continue
        if plan.year_from and paper.year < plan.year_from:
            continue
        if plan.year_to and paper.year > plan.year_to:
            continue
        text = (paper.title + " " + paper.abstract).casefold()
        if any(term.casefold() in text for term in plan.excluded_terms if term.strip()):
            continue
        all_words = set(re.findall(r"[\w-]+", text))
        hits = sorted(terms & all_words)
        paper.score = round(relevance[index], 3)
        paper.reason = "标题/摘要匹配词：" + ", ".join(hits[:8]) if hits else "数据源返回的相关候选，需人工核对"
        if not paper.abstract:
            paper.reason += "；摘要缺失"
        results.append(paper)
    # 这是透明的关键词基线分数，不是学术质量或可靠性评分。
    return sorted(results, key=lambda p: p.score, reverse=True)[:limit]


def lexical_text(paper):
    return f"{paper.title} {paper.title} {paper.abstract}"
