"""本地配置。读取接口不返回密钥；写入采用原子替换。"""
import json
import os
import threading
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.local.json"
LOCK = threading.Lock()
SECRETS = {"LLM_API_KEY", "EMBEDDING_API_KEY", "OPENALEX_API_KEY", "SEMANTIC_SCHOLAR_API_KEY"}
GENERATION_FIELDS = {"GENERATION_MODE", "LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "READ_MODEL", "WRITE_MODEL",
                     "EMBEDDING_BASE_URL", "EMBEDDING_API_KEY", "EMBEDDING_MODEL"}
FIELDS = SECRETS | GENERATION_FIELDS | {"SEARCH_MODEL"}


def raw():
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def value(name, default=""):
    return str(raw().get(name) or os.getenv(name, default)).strip()


def configured():
    return all(value(k) for k in ["LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"])


def normalize_llm_base_url(url):
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.netloc.lower() == "platform.deepseek.com" and parsed.path in {"", "/"} and not (parsed.params or parsed.query or parsed.fragment):
        return "https://api.deepseek.com"
    return url


def public():
    result = {k: value(k) for k in FIELDS - SECRETS}
    result.update({k + "_configured": bool(value(k)) for k in SECRETS})
    result["model_configured"] = configured()
    return result


def save(updates):
    if set(updates) - FIELDS:
        raise ValueError("包含不支持的配置字段")
    with LOCK:
        settings = raw()
        for key, val in updates.items():
            if not isinstance(val, str) or len(val) > 4000:
                raise ValueError("配置字段必须是长度合理的字符串")
            val = val.strip()
            if key in SECRETS and not val:
                continue
            if key == "GENERATION_MODE" and val not in {"local", "api"}:
                raise ValueError("请选择本地模型或 API 模型")
            if key.endswith("BASE_URL") and val:
                parsed = urlparse(val)
                if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query:
                    raise ValueError("接口地址应是 http/https 地址，不能包含用户名、密码或查询参数")
                if key == "LLM_BASE_URL":
                    val = normalize_llm_base_url(val)
                    if urlparse(val).hostname == "platform.deepseek.com":
                        raise ValueError("DeepSeek 官方 API 接口地址为 https://api.deepseek.com")
            settings[key] = val
        temporary = CONFIG_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(CONFIG_PATH)
    return public()
