from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class SearchInput(BaseModel):
    topic: str = Field(min_length=2, max_length=1000)
    keywords: str = Field(default="", max_length=300)
    year_from: int | None = Field(default=None, ge=1900, le=2100)
    year_to: int | None = Field(default=None, ge=1900, le=2100)
    limit: int = Field(default=10, ge=1, le=30)
    sources: list[Literal["openalex", "arxiv", "semantic_scholar"]] = Field(
        default_factory=lambda: ["openalex", "arxiv"], min_length=1, max_length=3
    )
    excluded_terms: list[str] = Field(default_factory=list, max_length=10)
    sort: Literal["relevance", "newest", "citations"] = "relevance"
    ranking: Literal["bm25", "hybrid", "rerank"] = "bm25"
    open_access_only: bool = False
    expand_search: bool = False

    @model_validator(mode="after")
    def validate_range(self):
        self.topic = self.topic.strip()
        if len(self.topic) < 2:
            raise ValueError("请填写至少两个字符的研究主题")
        if self.year_from and self.year_to and self.year_from > self.year_to:
            raise ValueError("开始年份不能晚于结束年份")
        self.sources = list(dict.fromkeys(self.sources))
        self.excluded_terms = [term.strip()[:100] for term in self.excluded_terms if term.strip()]
        return self


class SearchPlan(BaseModel):
    queries: list[str] = Field(min_length=1, max_length=2)
    focus: str = Field(max_length=500)
    year_from: int | None = Field(default=None, ge=1900, le=2100)
    year_to: int | None = Field(default=None, ge=1900, le=2100)
    excluded_terms: list[str] = Field(default_factory=list, max_length=10)


class Paper(BaseModel):
    id: str
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    doi: str = ""
    arxiv_id: str = ""
    abstract: str = ""
    url: str = ""
    venue: str = ""
    pdf_url: str = ""
    open_access: bool = False
    citation_count: int | None = Field(default=None, ge=0)
    publication_type: str = ""
    sources: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    score: float = 0
    reason: str = ""
    retrieved_at: str = Field(default_factory=lambda: datetime.now().astimezone().isoformat())


class PaperMeta(BaseModel):
    notes: str = Field(default="", max_length=30000)
    tags: list[str] = Field(default_factory=list, max_length=20)
    reading_status: Literal["unread", "reading", "read"] = "unread"
    collection_id: str = ""


class QuestionInput(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    paper_ids: list[str] = Field(min_length=1, max_length=20)
    history: list[dict[str, str]] = Field(default_factory=list, max_length=6)


class ReportInput(BaseModel):
    topic: str = Field(min_length=2, max_length=1000)
    paper_ids: list[str] = Field(min_length=1, max_length=12)


class TextImport(BaseModel):
    title: str = Field(min_length=2, max_length=500)
    text: str = Field(min_length=30, max_length=1500000)
    paper_id: str | None = None


class EvidenceClaim(BaseModel):
    text: str = Field(max_length=4000)
    evidence_ids: list[str] = Field(default_factory=list, max_length=12)


class EvidenceAnswer(BaseModel):
    claims: list[EvidenceClaim] = Field(default_factory=list, max_length=12)
    limitations: str = Field(default="", max_length=1000)


class ResearchOutline(BaseModel):
    sections: list[str] = Field(min_length=1, max_length=5)
