"""Offline Qwen inference for search planning and evidence-based generation."""

import json
import os
import threading
from functools import lru_cache
from pathlib import Path

from .models import SearchPlan


SYSTEM = (
    "你是学术检索规划器。把中文研究需求改写为1到2条简短英文论文检索式。"
    "只返回一个JSON对象，字段为queries、focus、year_from、year_to、excluded_terms。"
    "focus用中文。年份为整数，用户未指定时填null。排除词用英文，没有时填空列表。"
    "保留专有名词，不添加用户未要求的限制。"
)
ROOT = Path(__file__).resolve().parent.parent
_model_lock = threading.Lock()


def configured():
    return bool(os.getenv("PAPERDESK_QWEN_MODEL") and os.getenv("PAPERDESK_QWEN_ADAPTER"))


def available():
    model_path, adapter_path = _configured_paths()
    return (model_path / "config.json").is_file() and (adapter_path / "adapter_config.json").is_file()


def prompt_ids(tokenizer, question, system=SYSTEM):
    messages = [{"role": "system", "content": system}, {"role": "user", "content": question}]
    return tokenizer.apply_chat_template(
        messages, tokenize=True, return_dict=True, add_generation_prompt=True, enable_thinking=False,
    )["input_ids"]


def load_base_model(path):
    import torch
    from transformers import AutoModelForCausalLM, BitsAndBytesConfig

    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    return AutoModelForCausalLM.from_pretrained(
        path, local_files_only=True, device_map={"": 0}, dtype=dtype,
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=dtype,
        ),
    )


def generate_plan_text(model, tokenizer, question):
    return _generate(model, tokenizer, question, SYSTEM, 160)[0]


def _generate(model, tokenizer, question, system, max_new_tokens):
    import torch

    ids = torch.tensor([prompt_ids(tokenizer, question, system)], device=model.device)
    with torch.inference_mode():
        generated = model.generate(
            input_ids=ids, attention_mask=torch.ones_like(ids), max_new_tokens=max_new_tokens,
            do_sample=False, use_cache=True, pad_token_id=tokenizer.pad_token_id,
        )
    output = generated[0, ids.shape[1]:]
    return tokenizer.decode(output, skip_special_tokens=True).strip(), ids.shape[1], len(output)


@lru_cache(maxsize=1)
def _load_model(model_path, adapter_path):
    from peft import PeftModel
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(adapter_path, local_files_only=True)
    model = PeftModel.from_pretrained(load_base_model(model_path), adapter_path, local_files_only=True)
    return model.eval(), tokenizer


def _configured_paths():
    models = ROOT / "data" / "models"
    model_path = Path(os.getenv("PAPERDESK_QWEN_MODEL") or models / "qwen3-1.7b-base").resolve()
    adapter_path = Path(os.getenv("PAPERDESK_QWEN_ADAPTER") or models / "qwen3-1.7b-search-pilot" / "adapter").resolve()
    return model_path, adapter_path


def make_local_plan(topic):
    with _model_lock:
        model, tokenizer = _load_model(*_configured_paths())
        output = generate_plan_text(model, tokenizer, topic)
    plan = SearchPlan.model_validate_json(output, strict=True, extra="forbid")
    if plan.year_from and plan.year_to and plan.year_from > plan.year_to:
        raise ValueError("Invalid search year range")
    if not all(query.strip() and len(query) <= 200 for query in plan.queries):
        raise ValueError("Invalid search query")
    return plan


def generate_structured(output_type, system, prompt):
    from .models import EvidenceAnswer, ResearchOutline

    evidence_ids = {}
    if output_type is EvidenceAnswer:
        payload = json.loads(prompt)
        evidence = payload["evidence"]
        excerpts = []
        # Keep the highest-ranked passage from each paper before taking extra passages.
        seen = set()
        first, remaining = [], []
        for item in evidence:
            key = item["paper_id"]
            (remaining if key in seen else first).append(item)
            seen.add(key)
        for index, item in enumerate((first + remaining)[:16], 1):
            alias = f"E{index}"
            evidence_ids[alias] = item["id"]
            excerpts.append({"id": alias, "title": item["title"], "basis": item["basis"],
                             "page": item.get("page"), "text": item["text"][:1600]})
        payload["evidence"] = excerpts
        prompt = json.dumps(payload, ensure_ascii=False)
        system += (
            '\n只输出 JSON，格式为 {"claims":[{"text":"中文回答","evidence_ids":["E1"]}],"limitations":""}。'
            '引用使用所给短编号。直接回答任务，最多写三条。若已回答所问，limitations 留空；'
            '否则只说明任务明确要求但原文未提供的信息。证据没有答案时返回空 claims。'
        )
    elif output_type is ResearchOutline:
        system += '\n只输出 JSON，格式为 {"sections":["研究方法","实验发现","证据局限"]}。'
    else:
        raise ValueError("Unsupported local output type")

    with _model_lock:
        model, tokenizer = _load_model(*_configured_paths())
        with model.disable_adapter():
            output, input_tokens, output_tokens = _generate(model, tokenizer, prompt, system, 384)
    if output.startswith("```") and output.endswith("```"):
        output = output.split("\n", 1)[-1][:-3].strip()
    result = output_type.model_validate_json(output, strict=True, extra="forbid")
    if output_type is EvidenceAnswer:
        for claim in result.claims:
            claim.evidence_ids = [evidence_ids.get(key, key) for key in claim.evidence_ids]
    return result, {"model": "本地 Qwen3-1.7B", "input_tokens": input_tokens,
                    "output_tokens": output_tokens, "requests": 1}
