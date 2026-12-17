"""v2.3 上下文隔离与缓存优化模块：Prompt Caching 前缀规范化 + 并行 Subagent 编排器。"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import logging
import time
from typing import Any

from pydantic import BaseModel

from ai_chat_demo.agent.runner import AgentConfig, AgentRunner

logger = logging.getLogger(__name__)


# ============== 1. Prompt Caching 工程工具 ==============

def build_cache_friendly_messages(
    static_system_prompt: str,
    user_input: str,
    dynamic_context: str = "",
    history: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """构造对 Prompt Caching 友好的消息列表。

    核心原则（Static Prefix First）：
    - messages[0] 必须是 100% 静态不变的 system prompt（严禁拼入当前时间、随机 ID、动态检索结果！）
    - 所有每次请求都会变化的动态上下文（时间、用户画像、子 Agent 战报、RAG 片段）
      统一放在静态前缀之后，确保云厂商前缀缓存命中率最大化。
    """
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": static_system_prompt.strip()}
    ]
    if history:
        messages.extend(history)

    if dynamic_context.strip():
        messages.append(
            {
                "role": "user",
                "content": f"【本轮动态参考上下文】\n{dynamic_context.strip()}\n\n【用户需求】\n{user_input}",
            }
        )
    else:
        messages.append({"role": "user", "content": user_input})

    return messages


def extract_cached_tokens(response: Any) -> tuple[int, int, float]:
    """从模型响应 usage 中提取 (prompt_tokens, cached_tokens, cache_hit_rate)。

    兼容 OpenAI / Qwen / DeepSeek 常见字段：
    - OpenAI / 阿里百炼: response.usage.prompt_tokens_details.cached_tokens
    - DeepSeek: response.usage.prompt_cache_hit_tokens
    """
    usage = getattr(response, "usage", None)
    if usage is None:
        return 0, 0, 0.0

    prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
    cached_tokens = 0

    details = getattr(usage, "prompt_tokens_details", None)
    if details is not None:
        cached_tokens = int(getattr(details, "cached_tokens", 0) or 0)
    else:
        cached_tokens = int(getattr(usage, "prompt_cache_hit_tokens", 0) or 0)

    hit_rate = round((cached_tokens / prompt_tokens) * 100, 1) if prompt_tokens > 0 else 0.0
    return prompt_tokens, cached_tokens, hit_rate


# ============== 2. Subagent 上下文隔离与并行编排 ==============

@dataclass(frozen=True)
class SubagentSpec:
    """定义一个独立子 Agent 的角色、静态指令、专属工具集与资源预算。"""

    name: str
    system_prompt: str
    tools: list[dict[str, Any]] = field(default_factory=list)
    tool_executor: Callable[[str, str], dict[str, Any]] = field(
        default=lambda n, a: {"success": False, "error": "该子 Agent 未配置工具"}
    )
    max_steps: int = 4
    max_total_tokens: int = 6000


class SubagentReport(BaseModel):
    """子 Agent 交回主 Agent 的精炼战报（彻底隔离内部中间 tool_calls 噪音）。"""

    name: str
    task: str
    summary: str
    stop_reason: str
    steps_used: int
    isolated_tokens: int
    latency_ms: int


class SubagentOrchestrator:
    """主从编排器：把复杂子任务派发给多个独立隔离的 Subagent 并行执行，再由主 Agent 汇总。"""

    SYNTHESIS_SYSTEM_PROMPT = (
        "你是企业 AI 主控协调员。你已经把复杂需求拆解并委派给多位专家子 Agent 独立调查，"
        "下面会提供各位子 Agent 返回的精炼战报。请严格基于这些战报数据，为用户输出一份清晰、简洁、"
        "无冗余的最终综合回复，严禁编造战报中未出现的数据。"
    )

    def __init__(self, llm: Any, max_workers: int = 4) -> None:
        self.llm = llm
        self.max_workers = max_workers

    def run_one(self, spec: SubagentSpec, task: str) -> SubagentReport:
        """在完全独立的新上下文中运行单个 Subagent，只返回精炼战报。"""
        start = time.perf_counter()
        runner = AgentRunner(
            llm=self.llm,
            tools=spec.tools,
            tool_executor=spec.tool_executor,
            system_prompt=spec.system_prompt,
            config=AgentConfig(
                max_steps=spec.max_steps,
                max_total_tokens=spec.max_total_tokens,
                temperature=0.2,
            ),
        )
        # 关键：不传入主会话 history，子 Agent 始终从干净上下文起步
        result = runner.run(task)
        elapsed_ms = int((time.perf_counter() - start) * 1000)

        logger.info(
            "Subagent[%s] 完成: stop_reason=%s steps=%d isolated_tokens=%d latency=%dms",
            spec.name,
            result.stop_reason,
            len(result.steps),
            result.total_tokens,
            elapsed_ms,
        )
        return SubagentReport(
            name=spec.name,
            task=task,
            summary=result.answer,
            stop_reason=result.stop_reason,
            steps_used=len(result.steps),
            isolated_tokens=result.total_tokens,
            latency_ms=elapsed_ms,
        )

    def run_parallel(self, assignments: list[tuple[SubagentSpec, str]]) -> list[SubagentReport]:
        """并发执行多个互不依赖的 Subagent（总耗时约等于最慢那一个，而非累加）。"""
        if not assignments:
            return []
        if len(assignments) == 1:
            spec, task = assignments[0]
            return [self.run_one(spec, task)]

        workers = min(self.max_workers, len(assignments))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(self.run_one, spec, task) for spec, task in assignments]
            return [f.result() for f in futures]

    def synthesize(self, user_goal: str, reports: list[SubagentReport]) -> str:
        """主 Agent 仅基于各子 Agent 的简短战报汇总最终答案（同时利用静态系统提示词命中缓存）。"""
        report_blocks = [
            f"### 子 Agent：{r.name}（状态={r.stop_reason}，内部执行 {r.steps_used} 步）\n"
            f"- 委派任务：{r.task}\n"
            f"- 精炼结论：{r.summary}"
            for r in reports
        ]
        dynamic_ctx = "\n\n".join(report_blocks)
        messages = build_cache_friendly_messages(
            static_system_prompt=self.SYNTHESIS_SYSTEM_PROMPT,
            user_input=user_goal,
            dynamic_context=dynamic_ctx,
        )
        return self.llm.chat_normal(messages)