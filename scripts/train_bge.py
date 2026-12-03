"""Fine-tune Paperdesk's BGE embedding model on the SciFact training split."""

import argparse
import csv
import hashlib
import json
import random
from collections import Counter
from importlib import metadata
from pathlib import Path

from benchmark_search import read_jsonl
from paperdesk.evidence import BM25Index
from paperdesk.models import Paper
from paperdesk.retrieval import lexical_text
from paperdesk.search_ranking import (
    EMBEDDING_MODEL, EMBEDDING_REVISION, QUERY_PROMPT, load_embedding_model, paper_text, rank_scores,
)


def training_pairs(dataset, seed):
    papers = [Paper(id=str(row["_id"]), title=row["title"], abstract=row["text"])
              for row in read_jsonl(dataset / "corpus.jsonl")]
    positions = {paper.id: index for index, paper in enumerate(papers)}
    documents = [paper_text(paper) for paper in papers]
    queries = {str(row["_id"]): row["text"] for row in read_jsonl(dataset / "queries.jsonl")}
    normalized = {key: " ".join(query.split()).casefold() for key, query in queries.items()}
    query_counts = Counter(normalized.values())
    qrels = {}
    with (dataset / "qrels" / "train.tsv").open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            query_id = row["query-id"]
            if int(row["score"]) > 0 and query_counts[normalized[query_id]] == 1:
                qrels.setdefault(query_id, set()).add(positions[row["corpus-id"]])

    rng = random.Random(seed)
    ids = sorted(qrels)
    rng.shuffle(ids)
    validation_size = max(1, round(len(ids) * .1))
    if len(ids) <= validation_size:
        raise ValueError("SciFact training data must contain at least two unique labeled queries")
    validation_ids, train_ids = ids[:validation_size], ids[validation_size:]
    bm25 = BM25Index(lexical_text(paper) for paper in papers)

    def triplets(query_ids):
        for query_id in query_ids:
            query = queries[query_id]
            positives = qrels[query_id]
            scores = bm25.score(query)
            candidates = [index for index in rank_scores(scores) if index not in positives][:20]
            for positive in sorted(positives):
                yield {"query": query, "positive": documents[positive], "negative": documents[rng.choice(candidates)]}

    return list(triplets(train_ids)), list(triplets(validation_ids)), train_ids, validation_ids


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--epochs", default=2, type=int)
    parser.add_argument("--batch-size", default=8, type=int)
    parser.add_argument("--max-length", default=384, type=int)
    parser.add_argument("--seed", default=42, type=int)
    args = parser.parse_args()
    if min(args.epochs, args.batch_size, args.max_length) < 1:
        parser.error("epochs, batch size and max length must be positive")
    if args.output.exists():
        parser.error("choose a new output directory")

    from datasets import Dataset
    import torch
    from sentence_transformers import SentenceTransformerTrainer, SentenceTransformerTrainingArguments
    from sentence_transformers.sentence_transformer.losses import MultipleNegativesRankingLoss
    from sentence_transformers.sentence_transformer.training_args import BatchSamplers

    train, validation, train_ids, validation_ids = training_pairs(args.dataset, args.seed)
    print(f"Training: {len(train_ids)} queries / {len(train)} triplets. "
          f"Validation: {len(validation_ids)} queries / {len(validation)} triplets.", flush=True)
    model = load_embedding_model()
    original_max_length = model.max_seq_length
    model.max_seq_length = min(args.max_length, original_max_length)
    learning_rate = 2e-5
    training_args = SentenceTransformerTrainingArguments(
        output_dir=str(args.output / "checkpoints"),
        num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=args.batch_size,
        learning_rate=learning_rate,
        warmup_steps=.1,
        batch_sampler=BatchSamplers.NO_DUPLICATES,
        prompts={"query": QUERY_PROMPT},
        eval_strategy="epoch",
        save_strategy="epoch",
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        greater_is_better=False,
        save_total_limit=2,
        fp16=torch.cuda.is_available(),
        seed=args.seed,
        report_to="none",
        logging_steps=20,
    )
    trainer = SentenceTransformerTrainer(
        model=model, args=training_args, train_dataset=Dataset.from_list(train),
        eval_dataset=Dataset.from_list(validation), loss=MultipleNegativesRankingLoss(model),
    )
    trainer.train()
    model.max_seq_length = original_max_length
    model.save_pretrained(str(args.output / "model"))
    manifest = {
        "base_model": EMBEDDING_MODEL,
        "base_revision": EMBEDDING_REVISION,
        "train_qrels_sha256": hashlib.sha256((args.dataset / "qrels" / "train.tsv").read_bytes()).hexdigest(),
        "train_queries": len(train_ids), "validation_queries": len(validation_ids),
        "train_triplets": len(train), "validation_triplets": len(validation),
        "seed": args.seed, "epochs": args.epochs, "batch_size": args.batch_size,
        "training_max_length": min(args.max_length, original_max_length),
        "device": str(model.device), "best_validation_loss": trainer.state.best_metric,
        "learning_rate": learning_rate,
        "mixed_precision": "fp16" if torch.cuda.is_available() else "fp32",
        "versions": {name: metadata.version(name) for name in ("torch", "sentence-transformers", "transformers")},
    }
    (args.output / "training.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Saved checkpoint to {args.output / 'model'}", flush=True)


if __name__ == "__main__":
    main()
