"""Offline evaluation of saved search runs against human judgments."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paperdesk.storage import Store


def score(papers, judgments, k):
    if k < 1:
        raise ValueError('k must be positive')
    if any(value not in (None, 0, 1) for value in judgments.values()):
        raise ValueError('relevance must be null, 0 or 1')
    top = papers[:k]
    judged = [p for p in top if judgments.get(p['id']) is not None]
    hits = sum(judgments.get(p['id']) == 1 for p in top)
    relevant_pool = sum(value == 1 for value in judgments.values())
    return {'k': k, 'returned': len(top), 'judged': len(judged), 'relevant': hits,
            'judgment_coverage': len(judged)/len(top) if top else None,
            'judged_precision': hits/len(judged) if judged else None,
            'precision_at_k': hits/k if len(judged) == len(top) else None,
            'recall_at_k_in_labeled_pool': hits/relevant_pool if relevant_pool else None,
            'scope': 'Human-labeled pool only. Not global academic-search recall.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=ROOT/'data/paperdesk.sqlite3')
    parser.add_argument('--run-id')
    parser.add_argument('--template', type=Path)
    parser.add_argument('--labels', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--k', type=int, default=5)
    args = parser.parse_args()
    store = Store(args.db)
    if args.template:
        run = store.get_run(args.run_id)
        if not run:
            parser.error('--run-id must identify an existing run')
        output = {'run_id': run['id'], 'topic': run['topic'], 'judgments': [
            {'paper_id': p['id'], 'title': p['title'], 'relevance': None} for p in run['papers']]}
        destination = args.template
    else:
        if not args.labels:
            parser.error('provide --labels or --run-id with --template')
        labels = json.loads(args.labels.read_text(encoding='utf-8-sig'))
        run = store.get_run(labels['run_id'])
        if not run:
            parser.error('labels refer to an unknown run')
        judgments = {r['paper_id']: r['relevance'] for r in labels['judgments']}
        if len(judgments) != len(labels['judgments']):
            parser.error('duplicate paper_id in judgments')
        output = {'run_id': run['id'], 'topic': run['topic'], 'search_status': run.get('status'),
                  'duration_seconds': run.get('duration_seconds'), **score(run['papers'], judgments, args.k)}
        destination = args.output
    text = json.dumps(output, ensure_ascii=False, indent=2)
    if destination:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding='utf-8')
        print(str(destination.resolve()))
    else:
        print(text)


if __name__ == '__main__':
    main()
