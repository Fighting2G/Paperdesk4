"""Local semantic ranking for eligible paper candidates."""

import logging
import os
import threading
from functools import lru_cache
from pathlib import Path


EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
EMBEDDING_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L6-v2"
RERANKER_REVISION = "233902d25c440f23af6f7d6e94d2946bac0bee0a"
RERANK_DEPTH = 30
RRF_K = 60
QUERY_PROMPT = "Represent this sentence for searching relevant passages: "

_model_lock = threading.Lock()
logger = logging.getLogger(__name__)


def embedding_model():
    return load_embedding_model(os.getenv("PAPERDESK_EMBEDDING_PATH") or None)


@lru_cache(maxsize=2)
def load_embedding_model(path=None):
    from sentence_transformers import SentenceTransformer

    if path:
        local = Path(path).expanduser().resolve()
        if not (local / "modules.json").is_file():
            raise ValueError("PAPERDESK_EMBEDDING_PATH must point to a saved SentenceTransformer model")
        return SentenceTransformer(str(local), local_files_only=True, trust_remote_code=False)
    return SentenceTransformer(EMBEDDING_MODEL, revision=EMBEDDING_REVISION, trust_remote_code=False)


@lru_cache(maxsize=1)
def reranker_model():
    from sentence_transformers import CrossEncoder

    return CrossEncoder(RERANKER_MODEL, revision=RERANKER_REVISION, max_length=384, trust_remote_code=False)


def paper_text(paper):
    return f"{paper.title}\n{paper.abstract}".strip()


def encode_documents(documents):
    return embedding_model().encode(documents, batch_size=32, normalize_embeddings=True, show_progress_bar=False)


def encode_queries(queries):
    return embedding_model().encode(
        queries, prompt=QUERY_PROMPT, normalize_embeddings=True, show_progress_bar=False,
    )


def rank_scores(scores):
    return sorted(range(len(scores)), key=lambda index: (-scores[index], index))


def hybrid_order(lexical_order, dense_scores):
    dense_order = rank_scores(dense_scores)
    fused = dict.fromkeys(dense_order, 0.0)
    for order in (lexical_order, dense_order):
        for rank, index in enumerate(order, start=1):
            fused[index] += 1 / (RRF_K + rank)
    return sorted(fused, key=lambda index: (-fused[index], index))


def rerank_order(queries, documents, order):
    shortlist = order[:RERANK_DEPTH]
    model = reranker_model()
    scores = model.predict(
        [(query, documents[index]) for query in queries for index in shortlist],
        batch_size=16, show_progress_bar=False,
    ).reshape(len(queries), len(shortlist)).max(axis=0)
    return [shortlist[index] for index in rank_scores(scores)] + order[RERANK_DEPTH:]


def rank_papers(papers, queries, strategy):
    """Return the ranked papers, the strategy actually used, and warnings."""
    if not papers or strategy == "bm25":
        return papers, "bm25", []
    documents = [paper_text(paper) for paper in papers]
    warnings = []
    # Serialize local model loading and inference across concurrent search jobs.
    with _model_lock:
        try:
            dense_scores = (encode_queries(queries) @ encode_documents(documents).T).max(axis=0)
            lexical_order = [index for index, paper in enumerate(papers) if paper.score > 0]
            order = hybrid_order(lexical_order, dense_scores)
        except Exception as exc:
            logger.warning("Paper embedding failed (%s)", type(exc).__name__)
            return papers, "bm25", ["本地向量模型不可用，本次使用 BM25 排序。"]
        actual = "hybrid"
        if strategy == "rerank":
            try:
                order = rerank_order(queries, documents, order)
                actual = "rerank"
            except Exception as exc:
                logger.warning("Paper reranking failed (%s)", type(exc).__name__)
                warnings.append("本地精排模型不可用，本次使用混合排序。")
    return [papers[index] for index in order], actual, warnings
