import asyncio
import logging
import os
from urllib.parse import urlparse

import httpx

from . import config, local_planner


# Pydantic AI prints an onboarding banner on the first model call. It is useful
# in a terminal demo, but noisy when this module is running behind the web app.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
logger = logging.getLogger("uvicorn.error")


class ModelUnavailable(RuntimeError):
    pass


def generation_mode():
    mode = config.value("GENERATION_MODE")
    if mode in {"local", "api"}:
        return mode
    if os.getenv("PAPERDESK_LOCAL_GENERATION") == "1":
        return "local"
    return "api"


def local_generation_enabled():
    return generation_mode() == "local"


def chat_model_settings(base_url):
    settings = {"temperature": 0.1, "max_tokens": 3500}
    hostname = (urlparse(base_url).hostname or "").lower()
    # Qwen 3.8 enables thinking by default. DashScope rejects Pydantic AI's
    # required output tool while thinking is enabled, so structured calls
    # must explicitly disable thinking for this provider.
    if hostname == "dashscope.aliyuncs.com" or hostname.endswith(".dashscope.aliyuncs.com") or hostname.endswith(".maas.aliyuncs.com"):
        settings["extra_body"] = {"enable_thinking": False}
    elif hostname == "api.deepseek.com":
        settings["extra_body"] = {"thinking": {"type": "disabled"}}
    return settings


async def structured(output_type, system, prompt, stage="READ", timeout=90):
    from .models import EvidenceAnswer, ResearchOutline

    if local_generation_enabled() and output_type in (EvidenceAnswer, ResearchOutline):
        if not local_planner.available():
            raise ModelUnavailable("找不到本地 Qwen 模型或适配器，请检查模型目录或切换到 API 模型。")
        try:
            return await asyncio.to_thread(local_planner.generate_structured, output_type, system, prompt)
        except Exception as exc:
            raise ModelUnavailable("本地 Qwen 生成失败或未返回有效格式，请重试。") from exc
    if not config.configured():
        raise ModelUnavailable("请先在设置中配置模型地址、名称和密钥")
    from pydantic_ai import Agent
    from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError, UnexpectedModelBehavior
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider
    model_name = config.value(stage + "_MODEL") or config.value("LLM_MODEL")
    base_url = config.normalize_llm_base_url(config.value("LLM_BASE_URL"))
    try:
        # Use the same system proxy discovery as the other Paperdesk HTTP clients.
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=min(15, timeout))) as client:
            model = OpenAIChatModel(model_name, provider=OpenAIProvider(
                base_url=base_url, api_key=config.value("LLM_API_KEY"), http_client=client))
            agent = Agent(model, output_type=output_type, retries=1, system_prompt=system,
                          model_settings=chat_model_settings(base_url))
            result = await asyncio.wait_for(agent.run(prompt), timeout=timeout)
        usage = result.usage
        return result.output, {"model": model_name, "input_tokens": usage.input_tokens,
                               "output_tokens": usage.output_tokens, "requests": usage.requests}
    except asyncio.CancelledError:
        raise
    except ModelHTTPError as exc:
        status = exc.status_code
        detail = {
            400: "请求格式或模型参数不兼容",
            401: "API 密钥未通过认证",
            402: "API 账户余额不足",
            403: "当前密钥没有访问权限",
            404: "请检查 API 地址和模型名称",
            429: "已达到 API 请求频率或配额上限",
        }.get(status, "模型服务请求失败")
        raise ModelUnavailable(f"模型 API 返回 HTTP {status}，{detail}。") from exc
    except TimeoutError as exc:
        raise ModelUnavailable("模型 API 响应超时，请稍后重试。") from exc
    except UnexpectedModelBehavior as exc:
        raise ModelUnavailable("模型 API 未返回可用的结构化结果，请检查模型是否支持工具调用。") from exc
    except ModelAPIError as exc:
        causes = []
        cause = exc
        while cause is not None:
            causes.append(type(cause).__name__)
            cause = cause.__cause__
        logger.warning("Model API transport failure for %s: %s",
                       urlparse(base_url).hostname, " -> ".join(causes))
        raise ModelUnavailable("未能连接模型 API，请检查网络和接口地址。") from exc
    except Exception as exc:
        raise ModelUnavailable("模型调用失败或输出格式不兼容，请检查配置后重试") from exc
