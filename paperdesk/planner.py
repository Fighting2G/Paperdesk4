"""模型只生成检索计划；论文元数据始终来自学术 API。"""
import asyncio
import logging
import re

from .models import SearchInput, SearchPlan
from . import config, local_planner
from .llm import chat_model_settings


logger = logging.getLogger(__name__)


def model_configured() -> bool:
    return config.configured()


async def make_plan(request: SearchInput) -> tuple[SearchPlan, str, list[str]]:
    warnings = []
    plan = SearchPlan(queries=[request.keywords.strip() or request.topic], focus=request.topic[:500])
    mode = "关键词检索"
    if request.keywords.strip():
        mode = "手动检索词"
    elif local_planner.configured():
        try:
            plan = await asyncio.to_thread(local_planner.make_local_plan, request.topic)
            mode = "本地 Qwen3-1.7B（微调版）"
        except Exception as exc:
            logger.warning("Local search planning failed (%s)", type(exc).__name__)
            warnings.append("本地 Qwen 未生成有效检索计划，已使用原始关键词。可在更多条件中填写英文检索词。")
    elif model_configured():
        try:
            from pydantic_ai import Agent
            from pydantic_ai.models.openai import OpenAIChatModel
            from pydantic_ai.providers.openai import OpenAIProvider

            base_url = config.normalize_llm_base_url(config.value("LLM_BASE_URL"))
            model = OpenAIChatModel(
                config.value("SEARCH_MODEL") or config.value("LLM_MODEL"),
                provider=OpenAIProvider(base_url=base_url, api_key=config.value("LLM_API_KEY")),
            )
            agent = Agent(
                model, output_type=SearchPlan,
                model_settings=chat_model_settings(base_url),
                system_prompt=(
                    "你是学术检索规划器。只生成计划，不生成论文。将研究需求转为1到2个简短英文检索短语；"
                    "保留用户要求的年份与排除词，未要求时不要臆造限制。queries不能为空且每条不超过200字符。"
                    "focus用中文解释检索目标。不得声称已搜索或读过论文。"
                ),
            )
            result = await asyncio.wait_for(agent.run(request.topic), timeout=40)
            plan = result.output
            mode = "模型检索规划"
        except Exception:
            warnings.append("模型规划未完成，已退回原始关键词搜索；可填写英文检索词后重试。")
    else:
        warnings.append("模型尚未配置：本次直接搜索输入内容，建议填写英文检索词。")
    plan.queries = list(dict.fromkeys(q.strip()[:200] for q in plan.queries if q.strip()))[:2]
    if not plan.queries:
        plan.queries = [request.keywords.strip() or request.topic]
    # 表单中的明确设置优先于模型建议。
    plan.year_from = request.year_from if request.year_from is not None else plan.year_from
    plan.year_to = request.year_to if request.year_to is not None else plan.year_to
    if plan.year_from and plan.year_to and plan.year_from > plan.year_to:
        raise ValueError("检索计划的年份区间冲突，请在表单中明确起止年份")
    plan.excluded_terms = list(dict.fromkeys([*request.excluded_terms, *plan.excluded_terms]))[:10]
    if re.search(r"[\u4e00-\u9fff]", plan.queries[0]):
        warnings.append("当前检索词含中文；部分数据源对英文关键词的覆盖更好。")
    return plan, mode, warnings
