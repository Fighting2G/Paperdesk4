"""Compare paper ranking stages on the official BEIR SciFact test split."""

import argparse
import csv
import hashlib
import json
import math
import os
import statistics
import sys
import time
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from paperdesk.evidence import BM25Index
from paperdesk.models import Paper
from paperdesk.retrieval import lexical_text
from paperdesk.search_ranking import (
    EMBEDDING_MODEL, EMBEDDING_REVISION, RERANKER_MODEL, RERANKER_REVISION, RERANK_DEPTH, RRF_K,
    embedding_model, encode_documents, encode_queries, hybrid_order, paper_text, rank_scores,
    rerank_order, reranker_model,
)


def read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def metrics(order, relevant):
    top = [doc_id in relevant for doc_id in order[:10]]
    ideal_dcg = sum(1 / math.log2(rank + 1) for rank in range(1, min(10, len(relevant)) + 1))
    return {
        "precision@5": sum(top[:5]) / 5,
        "recall@10": sum(top) / len(relevant),
        "mrr@10": next((1 / rank for rank, hit in enumerate(top, start=1) if hit), 0),
        "ndcg@10": sum(1 / math.log2(rank + 1) for rank, hit in enumerate(top, start=1) if hit) / ideal_dcg,
    }


def benchmark(dataset, include_rerank=True):
    paths = [dataset / "corpus.jsonl", dataset / "queries.jsonl", dataset / "qrels" / "test.tsv"]
    papers = [Paper(id=str(row["_id"]), title=row["title"], abstract=row["text"]) for row in read_jsonl(paths[0])]
    ids = [paper.id for paper in papers]
    queries = {str(row["_id"]): row["text"] for row in read_jsonl(paths[1])}
    qrels = {}
    with paths[2].open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            if int(row["score"]) > 0:
                qrels.setdefault(row["query-id"], set()).add(row["corpus-id"])
    if not qrels or len(set(ids)) != len(ids) or not qrels.keys() <= queries.keys() or not set.union(*qrels.values()) <= set(ids):
        raise ValueError("SciFact corpus, queries and test qrels do not match")

    documents = [paper_text(paper) for paper in papers]
    started = time.perf_counter()
    bm25 = BM25Index(lexical_text(paper) for paper in papers)
    bm25_index_seconds = time.perf_counter() - started
    started = time.perf_counter()
    embedding_model()
    if include_rerank:
        reranker_model()
    model_load_seconds = time.perf_counter() - started
    print(f"Encoding {len(documents)} SciFact abstracts", flush=True)
    started = time.perf_counter()
    vectors = encode_documents(documents)
    document_encoding_seconds = time.perf_counter() - started

    results = {"bm25": [], "hybrid": []}
    if include_rerank:
        results["rerank"] = []
    latencies = {name: [] for name in results}
    for offset, (query_id, relevant) in enumerate(qrels.items(), start=1):
        query = queries[query_id]
        started = time.perf_counter()
        scores = bm25.score(query)
        lexical = rank_scores(scores)
        lexical_done = time.perf_counter()
        dense = (encode_queries([query]) @ vectors.T)[0]
        fused = hybrid_order([index for index in lexical if scores[index] > 0], dense)
        hybrid_done = time.perf_counter()
        stages = [("bm25", lexical, lexical_done), ("hybrid", fused, hybrid_done)]
        if include_rerank:
            reranked = rerank_order([query], documents, fused)
            stages.append(("rerank", reranked, time.perf_counter()))
        for name, order, finished in stages:
            results[name].append(metrics([ids[index] for index in order[:10]], relevant))
            latencies[name].append((finished - started) * 1000)
        if offset % 25 == 0 or offset == len(qrels):
            print(f"Evaluated {offset}/{len(qrels)} queries", flush=True)

    local_path = os.getenv("PAPERDESK_EMBEDDING_PATH")
    weights_sha256 = None
    if local_path:
        weights_path = Path(local_path) / "model.safetensors"
        if weights_path.is_file():
            with weights_path.open("rb") as weights:
                weights_sha256 = hashlib.file_digest(weights, "sha256").hexdigest()
    return {
        "dataset": "BEIR SciFact / test",
        "dataset_url": "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/scifact.zip",
        "dataset_sha256": {path.relative_to(dataset).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths},
        "queries": len(qrels),
        "corpus": len(papers),
        "judgments": "Official positive qrels; unjudged documents are scored as nonrelevant.",
        "setup": {
            "embedding_model": Path(local_path).resolve().name if local_path else EMBEDDING_MODEL,
            "embedding_revision": None if local_path else EMBEDDING_REVISION,
            "embedding_weights_sha256": weights_sha256,
            "reranker_model": RERANKER_MODEL if include_rerank else None,
            "reranker_revision": RERANKER_REVISION if include_rerank else None,
            "rerank_depth": RERANK_DEPTH if include_rerank else None, "rrf_k": RRF_K,
            "device": str(embedding_model().device),
            "versions": {package: metadata.version(package) for package in ("torch", "sentence-transformers", "transformers")},
            "bm25_index_seconds": round(bm25_index_seconds, 3),
            "model_load_seconds": round(model_load_seconds, 3),
            "document_encoding_seconds": round(document_encoding_seconds, 3),
            "latency_scope": "Local per-query stages with an in-memory index and precomputed document vectors. Excludes metadata APIs and query rewriting.",
        },
        "results": {
            name: {
                **{key: round(statistics.fmean(row[key] for row in rows), 6) for key in rows[0]},
                "p50_ms": round(statistics.median(latencies[name]), 2),
                "p95_ms": round(sorted(latencies[name])[math.ceil(.95 * len(rows)) - 1], 2),
            }
            for name, rows in results.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path, help="Extracted BEIR SciFact directory")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--embedding-path", type=Path, help="Local SentenceTransformer checkpoint")
    parser.add_argument("--skip-rerank", action="store_true")
    args = parser.parse_args()
    if args.embedding_path:
        os.environ["PAPERDESK_EMBEDDING_PATH"] = str(args.embedding_path.resolve())
    result = benchmark(args.dataset, include_rerank=not args.skip_rerank)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["results"], indent=2))


if __name__ == "__main__":
    main()
