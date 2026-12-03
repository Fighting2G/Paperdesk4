"""Train and evaluate an offline QLoRA adapter for Paperdesk search plans."""

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from paperdesk.models import SearchPlan
from paperdesk.local_planner import generate_plan_text, load_base_model, prompt_ids


def read_examples(path):
    rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
    for row in rows:
        row['plan'] = SearchPlan.model_validate(row['plan'])
    return rows


def evaluate(model, tokenizer, examples):
    model.eval()
    rows = []
    for example in examples:
        text = generate_plan_text(model, tokenizer, example['question'])
        row = {'question': example['question'], 'output': text}
        try:
            raw = json.loads(text)
            if not isinstance(raw, dict) or set(raw) != set(SearchPlan.model_fields):
                raise ValueError('Unexpected fields')
            plan = SearchPlan.model_validate(raw, strict=True)
        except ValueError:
            row.update(valid=False, constraints=False, keywords=False)
        else:
            target = example['plan']
            query_text = ' '.join(plan.queries).casefold()
            row.update(
                valid=all(q.strip() and len(q) <= 200 for q in plan.queries),
                constraints=(plan.year_from, plan.year_to, {s.casefold() for s in plan.excluded_terms})
                == (target.year_from, target.year_to, {s.casefold() for s in target.excluded_terms}),
                keywords=all(any(term in query_text for term in group) for group in example['terms']),
            )
        row['all_correct'] = row['valid'] and row['constraints'] and row['keywords']
        rows.append(row)
    return {
        'total': len(rows), 'valid': sum(row['valid'] for row in rows),
        'constraints': sum(row['valid'] and row['constraints'] for row in rows),
        'keywords': sum(row['valid'] and row['keywords'] for row in rows),
        'all_correct': sum(row['all_correct'] for row in rows), 'examples': rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', required=True, type=Path)
    parser.add_argument('--data', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--epochs', type=int, default=3)
    parser.add_argument('--batch-size', type=int, default=1)
    parser.add_argument('--accumulation', type=int, default=4)
    parser.add_argument('--learning-rate', type=float, default=1e-4)
    parser.add_argument('--init-adapter', type=Path)
    args = parser.parse_args()
    if min(args.epochs, args.batch_size, args.accumulation) < 1 or args.learning_rate <= 0 or args.output.exists():
        parser.error('use positive training parameters and a new output directory')

    import torch
    from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training
    from transformers import AutoTokenizer

    train = read_examples(args.data / 'train.jsonl')
    test = read_examples(args.data / 'test.jsonl')
    train_questions = {row['question'] for row in train}
    test_questions = {row['question'] for row in test}
    if not train or not test or train_questions & test_questions:
        raise ValueError('Training and test questions must be present and disjoint')

    seed = 42
    rng = random.Random(seed)
    torch.manual_seed(seed)
    torch.cuda.reset_peak_memory_stats()
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    tokenizer = AutoTokenizer.from_pretrained(args.model, local_files_only=True)
    model = load_base_model(args.model)
    model = prepare_model_for_kbit_training(
        model, gradient_checkpointing_kwargs={'use_reentrant': False},
    )
    if args.init_adapter:
        model = PeftModel.from_pretrained(model, args.init_adapter, is_trainable=True, local_files_only=True)
        before = evaluate(model, tokenizer, test)
    else:
        model = get_peft_model(model, LoraConfig(
            r=8, lora_alpha=16, target_modules=['q_proj', 'k_proj', 'v_proj', 'o_proj'],
            lora_dropout=0.05, task_type='CAUSAL_LM',
        ))
        with model.disable_adapter():
            before = evaluate(model, tokenizer, test)
    model.print_trainable_parameters()
    print('Before:', {k: v for k, v in before.items() if k != 'examples'}, flush=True)
    args.output.mkdir(parents=True)
    (args.output / 'baseline.json').write_text(json.dumps(before, ensure_ascii=False, indent=2), encoding='utf-8')

    examples = []
    for row in train:
        prefix = prompt_ids(tokenizer, row['question'])
        answer = tokenizer.encode(row['plan'].model_dump_json(), add_special_tokens=False) + [tokenizer.eos_token_id]
        if len(prefix) + len(answer) > 512:
            raise ValueError('Training example exceeds 512 tokens')
        examples.append((prefix + answer, [-100] * len(prefix) + answer))

    model.train()
    model.config.use_cache = False
    accumulation = args.accumulation
    batch_size = args.batch_size
    step_size = accumulation * batch_size
    params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(params, lr=args.learning_rate)
    started = time.perf_counter()
    losses = []
    for epoch in range(args.epochs):
        rng.shuffle(examples)
        running_loss = 0.0
        for start in range(0, len(examples), step_size):
            group = examples[start:start + step_size]
            optimizer.zero_grad(set_to_none=True)
            for offset in range(0, len(group), batch_size):
                batch = group[offset:offset + batch_size]
                width = max(len(ids) for ids, _ in batch)
                ids = [ids + [tokenizer.pad_token_id] * (width-len(ids)) for ids, _ in batch]
                mask = [[1] * len(ids) + [0] * (width-len(ids)) for ids, _ in batch]
                labels = [labels + [-100] * (width-len(labels)) for _, labels in batch]
                loss = model(
                    input_ids=torch.tensor(ids, device='cuda'),
                    attention_mask=torch.tensor(mask, device='cuda'),
                    labels=torch.tensor(labels, device='cuda'),
                ).loss
                value = loss.item()
                if not math.isfinite(value):
                    raise RuntimeError('Non-finite training loss')
                (loss * (len(batch) / len(group))).backward()
                running_loss += value * len(batch)
            torch.nn.utils.clip_grad_norm_(params, 1.0, error_if_nonfinite=True)
            optimizer.step()
            if (start // step_size + 1) % 10 == 0:
                seen = start + len(group)
                print(f'Epoch {epoch + 1}: {seen}/{len(examples)} examples, loss {running_loss/seen:.4f}, elapsed {time.perf_counter()-started:.0f}s', flush=True)
        losses.append(running_loss / len(examples))
        print(f'Epoch {epoch + 1}: loss {losses[-1]:.4f}', flush=True)

    elapsed = time.perf_counter() - started
    peak_gib = torch.cuda.max_memory_reserved() / 1024**3
    adapter_path = args.output / 'adapter'
    model.save_pretrained(adapter_path)
    tokenizer.save_pretrained(adapter_path)
    after = evaluate(model, tokenizer, test)
    report = {
        'model': str(args.model.resolve()), 'train_count': len(train), 'epochs': args.epochs,
        'data': str(args.data.resolve()), 'batch_size': batch_size,
        'init_adapter': str(args.init_adapter.resolve()) if args.init_adapter else None,
        'seed': seed, 'rank': model.peft_config['default'].r,
        'gradient_accumulation': accumulation, 'learning_rate': args.learning_rate,
        'compute_dtype': str(dtype), 'training_seconds': round(elapsed, 1),
        'peak_reserved_gib': round(peak_gib, 2), 'epoch_loss': losses,
        'before': before, 'after': after,
    }
    (args.output / 'results.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('After:', {k: v for k, v in after.items() if k != 'examples'}, flush=True)
    print(f'Adapter: {adapter_path}; peak reserved VRAM: {peak_gib:.2f} GiB', flush=True)


if __name__ == '__main__':
    main()
