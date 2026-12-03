"""Build reproducible synthetic supervision for the Paperdesk search planner."""

import argparse
import json
import random
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paperdesk.models import SearchPlan


def question_key(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False)+"\n" for row in rows), encoding="utf-8")


def variants(topic, rng):
    first = rng.randint(2017, 2023)
    last = rng.randint(first + 1, 2025)
    return [
        (topic, None, None, []),
        (f"帮我找关于{topic}的英文论文", None, None, []),
        (f"{first}—{last} 年的{topic}研究有哪些？", first, last, []),
        (f"检索{topic}的研究，只看 {first} 年及之后发表的工作", first, None, []),
        (f"请找 {last} 年以前关于{topic}的论文", None, last - 1, []),
        (f"想了解{topic}，不要综述和教程", None, None, ["survey", "review", "tutorial"]),
        (f"找 {first} 到 {last} 年讲{topic}的文章，排除博客", first, last, ["blog"]),
        (f"{topic}相关论文，只看 {first} 年之后的，不看综述", first + 1, None, ["survey", "review"]),
        (f"想读 {last} 年及以前的{topic}论文，排除社论和评论", None, last, ["editorial", "commentary"]),
        (f"找 {last} 年发表的{topic}论文，不要 tutorial", last, last, ["tutorial"]),
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", type=Path, required=True)
    parser.add_argument("--topics", type=Path, required=True)
    parser.add_argument("--holdout", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    pilot_train = read_jsonl(args.pilot / "train.jsonl")
    pilot_test = read_jsonl(args.pilot / "test.jsonl")
    holdout = read_jsonl(args.holdout)
    topics = [line.split("\t") for line in args.topics.read_text(encoding="utf-8").splitlines()
              if line.strip() and not line.startswith("#")]
    if len({question_key(topic[0]) for topic in topics}) != len(topics):
        raise ValueError("Duplicate topic")

    rng = random.Random(42)
    train = list(pilot_train)
    for topic, query in topics:
        for question, start, end, excluded in variants(topic, rng):
            plan = SearchPlan(queries=[query], focus=question, year_from=start, year_to=end,
                              excluded_terms=excluded)
            train.append({"question": question, "plan": plan.model_dump()})

    test = pilot_test + holdout
    train_keys = {question_key(row["question"]) for row in train}
    test_keys = {question_key(row["question"]) for row in test}
    if len(train_keys) != len(train) or len(test_keys) != len(test) or train_keys & test_keys:
        raise ValueError("Duplicate questions or train/test overlap after normalization")
    for row in test:
        SearchPlan.model_validate(row["plan"])
        if not row["terms"] or not all(row["terms"]):
            raise ValueError("Test examples must define keyword alternatives")

    rng.shuffle(train)
    args.output.mkdir(parents=True)
    write_jsonl(args.output / "train.jsonl", train)
    write_jsonl(args.output / "test.jsonl", test)
    info = {"seed": 42, "pilot_train": len(pilot_train), "synthetic_train": len(train)-len(pilot_train),
            "topics": len(topics), "pilot_test": len(pilot_test), "new_holdout": len(holdout)}
    (args.output / "manifest.json").write_text(json.dumps(info, indent=2)+"\n", encoding="utf-8")
    print(info)


if __name__ == "__main__":
    main()
