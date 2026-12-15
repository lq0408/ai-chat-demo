"""原生 ReAct Agent 执行引擎：可插拔工具、结构化轨迹追踪、自纠错与工程护栏。"""

from collections.abc import Callable
import json
import logging
import time
from typing import Any, Literal

from pydantic import BaseModel, Field
from ai_chat_demo.agent.context_manager import ContextCompactor,truncate_tool_output

logger = logging.getLogger(__name__)

# 工具执行器签名：(tool_name, raw_args_json) -> dict
ToolExecutor = Callable[[str, str], dict[str, Any]]

StopReason = Literal[
    "completed",      # 正常得到最终答案
    "max_steps",      # 触发最大步数护栏
    "repeat_loop",    # 触发重复调用熔断护栏
    "token_budget",   # 触发 Token 预算护栏
    "error",          # 模型调用发生不可恢复异常
]


class AgentConfig(BaseModel):
    """Agent 运行配置与工程护栏参数。"""

    max_steps: int = Field(default=6, ge=1, le=20, description="最大推理/工具循环步数")
    max_repeat_calls: int = Field(
        default=2, ge=1, le=5, description="相同(工具名+参数)连续或累计重复次数上限"
    )
    max_total_tokens: int = Field(
        default=12000, ge=500, description="单次任务累计 Token 预算上限"
    )
    temperature: float = Field(
        default=0.2, ge=0.0, le=1.0, description="Agent 决策建议用低温，减少工具参数幻觉"
    )
    max_tokens: int = Field(default=2048, ge=256, description="单次模型回复最大输出 Token")


class AgentStep(BaseModel):
    """记录 Agent 每一步的可观测轨迹（Trace）。"""

    step: int
    thought: str = ""
    tool_name: str | None = None
    tool_args: dict[str, Any] | str | None = None
    tool_output: Any = None
    success: bool = True
    error: str = ""
    latency_ms: int = 0


class AgentResult(BaseModel):
    """Agent 单次运行的完整结构化返回。"""

    answer: str
    stop_reason: StopReason
    steps: list[AgentStep] = Field(default_factory=list)
    total_tokens: int = 0
    total_latency_ms: int = 0


class AgentRunner:
    """不依赖重框架的原生 ReAct Agent 执行器。"""

    def __init__(
        self,
        llm: Any,
        tools: list[dict[str, Any]],
        tool_executor: ToolExecutor,
        system_prompt: str = "",
        config: AgentConfig | None = None,
        compactor: ContextCompactor | None = None,
    ) -> None:
        self.llm = llm
        self.tools = tools
        self.tool_executor = tool_executor
        self.system_prompt = system_prompt or (
            "你是一个严谨的企业 AI 助手。需要外部信息或执行操作时请调用合适的工具；"
            "如果工具返回错误，请仔细阅读错误信息并修正参数后重试，不要重复提交完全相同的错误参数。"
        )
        self.config = config or AgentConfig()
        self.compactor = compactor

    def run(
        self,
        user_input: str,
        history: list[dict[str, Any]] | None = None,
    ) -> AgentResult:
        """执行完整的 ReAct 循环：思考 -> 调工具 -> 观察结果 -> 反思或输出答案。"""
        start_all = time.perf_counter()
        messages: list[dict[str, Any]] = [{"role": "system", "content": self.system_prompt}]
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": user_input})

        steps: list[AgentStep] = []
        call_counter: dict[str, int] = {}
        total_tokens = 0

        for step_idx in range(1, self.config.max_steps + 1):
            step_start = time.perf_counter()

            # 1. 调用模型决策下一步（直接回答 or 调用工具）
            try:
                if self.compactor is not None:
                    messages, _ = self.compactor.compact_if_needed(messages)
                response = self._call_llm(messages)
            except Exception as exc:
                logger.exception("Agent 第 %d 步调用模型失败", step_idx)
                steps.append(
                    AgentStep(
                        step=step_idx,
                        success=False,
                        error=f"模型调用异常: {exc}",
                        latency_ms=_elapsed_ms(step_start),
                    )
                )
                return AgentResult(
                    answer=f"执行中断：模型服务异常（{exc}）",
                    stop_reason="error",
                    steps=steps,
                    total_tokens=total_tokens,
                    total_latency_ms=_elapsed_ms(start_all),
                )

            # 累计 Token 用量（兼容部分中转接口未返回 usage 的情况）
            usage = getattr(response, "usage", None)
            if usage and getattr(usage, "total_tokens", None):
                total_tokens += int(usage.total_tokens)

            message = response.choices[0].message
            thought = (message.content or "").strip()
            tool_calls = message.tool_calls or []

            # 2. 没有工具调用 => 模型认为信息已足够，正常收口
            if not tool_calls:
                steps.append(
                    AgentStep(
                        step=step_idx,
                        thought=thought,
                        success=True,
                        latency_ms=_elapsed_ms(step_start),
                    )
                )
                return AgentResult(
                    answer=thought or "已完成处理，但模型未返回文本内容。",
                    stop_reason="completed",
                    steps=steps,
                    total_tokens=total_tokens,
                    total_latency_ms=_elapsed_ms(start_all),
                )

            # 护栏 A：Token 预算检查（在继续派发工具前拦截）
            if total_tokens > self.config.max_total_tokens:
                logger.warning("触发 Token 预算护栏: %d > %d", total_tokens, self.config.max_total_tokens)
                steps.append(
                    AgentStep(
                        step=step_idx,
                        thought=thought,
                        success=False,
                        error=f"超出 Token 预算上限 ({total_tokens}/{self.config.max_total_tokens})",
                        latency_ms=_elapsed_ms(step_start),
                    )
                )
                return AgentResult(
                    answer="本次任务消耗的上下文预算已达上限，已安全中止执行，请拆分问题后重试。",
                    stop_reason="token_budget",
                    steps=steps,
                    total_tokens=total_tokens,
                    total_latency_ms=_elapsed_ms(start_all),
                )

            # 把本轮 assistant 的 tool_calls 写入对话上下文
            messages.append(
                {
                    "role": "assistant",
                    "content": message.content,
                    "tool_calls": [_dump_tool_call(tc) for tc in tool_calls],
                }
            )

            # 3. 依次执行本轮模型请求的所有工具
            for tc in tool_calls:
                fn_name = tc.function.name
                raw_args = tc.function.arguments or "{}"
                fingerprint = _make_call_fingerprint(fn_name, raw_args)
                call_counter[fingerprint] = call_counter.get(fingerprint, 0) + 1

                # 护栏 B：重复调用熔断（防止死循环）
                if call_counter[fingerprint] > self.config.max_repeat_calls:
                    logger.warning("触发重复调用熔断: %s", fingerprint)
                    steps.append(
                        AgentStep(
                            step=step_idx,
                            thought=thought,
                            tool_name=fn_name,
                            tool_args=_safe_parse_json(raw_args),
                            success=False,
                            error=f"重复调用熔断：{fn_name} 相同参数调用超过 {self.config.max_repeat_calls} 次",
                            latency_ms=_elapsed_ms(step_start),
                        )
                    )
                    return AgentResult(
                        answer="检测到重复执行相同操作，已自动熔断以防止死循环，请补充更明确的条件后重试。",
                        stop_reason="repeat_loop",
                        steps=steps,
                        total_tokens=total_tokens,
                        total_latency_ms=_elapsed_ms(start_all),
                    )

                tool_start = time.perf_counter()
                logger.info("Agent 第 %d 步调用工具 %s 参数=%s", step_idx, fn_name, raw_args[:200])
                tool_result = self.tool_executor(fn_name, raw_args)
                tool_ok = bool(tool_result.get("success", True)) if isinstance(tool_result, dict) else True
                tool_err = "" if tool_ok else str(tool_result.get("error", "工具执行失败"))

                steps.append(
                    AgentStep(
                        step=step_idx,
                        thought=thought,
                        tool_name=fn_name,
                        tool_args=_safe_parse_json(raw_args),
                        tool_output=tool_result,
                        success=tool_ok,
                        error=tool_err,
                        latency_ms=_elapsed_ms(tool_start),
                    )
                )

                # 自纠错引导：工具报错时追加简短反思提示，帮助模型修正参数而非盲目重试
                observation: Any = tool_result
                if not tool_ok and isinstance(tool_result, dict):
                    observation = {
                        **tool_result,
                        "_reflection_hint": "工具执行失败。请先检查错误信息与参数类型/取值，修正后再尝试，或直接向用户说明无法完成的原因。",
                    }

                observation = json.dumps(observation, ensure_ascii=False)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": truncate_tool_output(observation),
                    }
                )

        # 护栏 C：超过最大步数
        logger.warning("触发最大步数护栏: max_steps=%d", self.config.max_steps)
        return AgentResult(
            answer=f"已达到最大推理步数（{self.config.max_steps} 步），任务尚未完全收敛，请缩小问题范围后重试。",
            stop_reason="max_steps",
            steps=steps,
            total_tokens=total_tokens,
            total_latency_ms=_elapsed_ms(start_all),
        )

    def _call_llm(self, messages: list[dict[str, Any]]) -> Any:
        """统一底层模型调用入口，复用现有 Llmclient._create_with_retry。"""
        kwargs: dict[str, Any] = {
            "model": getattr(self.llm, "model", None),
            "messages": messages,
            "stream": False,
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        if self.tools:
            kwargs["tools"] = self.tools
        return self.llm._create_with_retry(**kwargs)


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _safe_parse_json(raw: str) -> dict[str, Any] | str:
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else raw
    except Exception:
        return raw


def _make_call_fingerprint(fn_name: str, raw_args: str) -> str:
    """对参数做 key 排序标准化，防止 {"a":1,"b":2} 和 {"b":2,"a":1} 绕过重复检测。"""
    parsed = _safe_parse_json(raw_args)
    if isinstance(parsed, dict):
        canonical = json.dumps(parsed, ensure_ascii=False, sort_keys=True)
    else:
        canonical = str(parsed).strip()
    return f"{fn_name}::{canonical}"


def _dump_tool_call(tc: Any) -> dict[str, Any]:
    """兼容真实 OpenAI Pydantic 对象与测试用的轻量 Stub 对象。"""
    if hasattr(tc, "model_dump"):
        return tc.model_dump()
    return {
        "id": tc.id,
        "type": "function",
        "function": {
            "name": tc.function.name,
            "arguments": tc.function.arguments,
        },
    }