"""v2.3 单元测试：验证 Prompt Caching 前缀稳定性、缓存指标提取、Subagent 上下文隔离与并行加速。"""

from dataclasses import dataclass, field
import time
import unittest
from typing import Any

from ai_chat_demo.agent.subagent import (
    SubagentOrchestrator,
    SubagentSpec,
    build_cache_friendly_messages,
    extract_cached_tokens,
)


@dataclass
class FakeFunction:
    name: str
    arguments: str


@dataclass
class FakeToolCall:
    id: str
    function: FakeFunction


@dataclass
class FakeMessage:
    content: str | None = ""
    tool_calls: list[FakeToolCall] | None = None


@dataclass
class FakeChoice:
    message: FakeMessage


@dataclass
class FakePromptDetails:
    cached_tokens: int


@dataclass
class FakeUsage:
    total_tokens: int = 300
    prompt_tokens: int = 200
    prompt_tokens_details: FakePromptDetails | None = None
    prompt_cache_hit_tokens: int = 0


@dataclass
class FakeResponse:
    choices: list[FakeChoice]
    usage: FakeUsage = field(default_factory=FakeUsage)


class ParallelFakeLLM:
    """线程安全的假模型：根据 system prompt 区分不同 Subagent，模拟真实耗时与多步调用。"""

    model = "fake-subagent-model"

    def __init__(self, delay_sec: float = 0.0) -> None:
        self.delay_sec = delay_sec
        self.synthesis_inputs: list[list[dict[str, Any]]] = []

    def _create_with_retry(self, **kwargs: Any) -> FakeResponse:
        if self.delay_sec > 0:
            time.sleep(self.delay_sec)
        msgs = kwargs["messages"]
        sys_text = msgs[0]["content"]
        has_tool_result = any(m.get("role") == "tool" for m in msgs)

        # 第 1 步调工具，第 2 步返回精炼战报
        if not has_tool_result:
            if "库存" in sys_text:
                return FakeResponse(
                    choices=[
                        FakeChoice(
                            FakeMessage(
                                tool_calls=[
                                    FakeToolCall("c1", FakeFunction("check_inventory", '{"product_name": "显示器"}'))
                                ]
                            )
                        )
                    ]
                )
            return FakeResponse(
                choices=[
                    FakeChoice(
                        FakeMessage(
                            tool_calls=[
                                FakeToolCall("c2", FakeFunction("get_order", '{"order_id": 1}'))
                            ]
                        )
                    )
                ]
            )

        if "库存" in sys_text:
            return FakeResponse(choices=[FakeChoice(FakeMessage(content="显示器剩余库存 11 台（低于警戒线 15）。"))])
        return FakeResponse(choices=[FakeChoice(FakeMessage(content="1 号订单状态正常，已发货。"))])

    def chat_normal(self, messages: list[dict[str, Any]], response_format=None) -> str:
        self.synthesis_inputs.append(messages)
        return "综合结论：显示器库存偏低（11 台）建议补货；1 号订单正常无需处理。"


class TestSubagentAndCache(unittest.TestCase):
    def test_cache_friendly_messages_keeps_static_system_prefix(self) -> None:
        """不同时间、不同动态上下文构造的消息，第 0 条静态 system 必须逐字节一致。"""
        m1 = build_cache_friendly_messages(
            static_system_prompt="你是严谨的企业助手。",
            user_input="查库存",
            dynamic_context="当前时间：2026-12-16 10:00",
        )
        m2 = build_cache_friendly_messages(
            static_system_prompt="你是严谨的企业助手。",
            user_input="查订单",
            dynamic_context="当前时间：2026-12-16 22:00",
        )
        self.assertEqual(m1[0], m2[0])
        self.assertIn("2026-12-16 10:00", m1[-1]["content"])
        self.assertNotIn("2026-12-16", m1[0]["content"])

    def test_extract_cached_tokens_supports_openai_and_deepseek_fields(self) -> None:
        """兼容 OpenAI/Qwen（prompt_tokens_details.cached_tokens）与 DeepSeek 字段。"""
        resp_openai = FakeResponse(
            choices=[],
            usage=FakeUsage(prompt_tokens=1000, prompt_tokens_details=FakePromptDetails(cached_tokens=800)),
        )
        self.assertEqual(extract_cached_tokens(resp_openai), (1000, 800, 80.0))

        resp_deepseek = FakeResponse(
            choices=[],
            usage=FakeUsage(prompt_tokens=1000, prompt_cache_hit_tokens=600),
        )
        self.assertEqual(extract_cached_tokens(resp_deepseek), (1000, 600, 60.0))

    def test_subagent_isolates_intermediate_tool_calls(self) -> None:
        """子 Agent 内部经历 2 步（调工具 + 总结），交回主 Agent 的战报仅含精炼摘要。"""
        llm = ParallelFakeLLM()
        orch = SubagentOrchestrator(llm)
        spec = SubagentSpec(
            name="inventory_scout",
            system_prompt="你是库存盘点专家",
            tool_executor=lambda n, a: {"success": True, "data": {"stock": 11, "raw_noise": "x" * 500}},
        )
        report = orch.run_one(spec, "检查显示器库存")

        self.assertEqual(report.stop_reason, "completed")
        self.assertEqual(report.steps_used, 2)
        self.assertIn("11 台", report.summary)
        # 内部工具返回的大段 raw_noise 绝对不会泄露到战报摘要中
        self.assertNotIn("raw_noise", report.summary)

    def test_subagent_parallel_execution_faster_than_serial(self) -> None:
        """2 个各耗时 ~0.2s（2 步 × 0.1s）的子 Agent 并行跑，总耗时应远小于串行 0.4s。"""
        llm = ParallelFakeLLM(delay_sec=0.1)
        orch = SubagentOrchestrator(llm, max_workers=2)

        spec_inv = SubagentSpec(
            name="inventory_scout",
            system_prompt="你是库存盘点专家",
            tool_executor=lambda n, a: {"success": True, "data": {"stock": 11}},
        )
        spec_ord = SubagentSpec(
            name="order_scout",
            system_prompt="你是订单巡检专家",
            tool_executor=lambda n, a: {"success": True, "data": {"order_id": 1}},
        )

        start = time.perf_counter()
        reports = orch.run_parallel([(spec_inv, "查显示器库存"), (spec_ord, "查 1 号订单")])
        elapsed = time.perf_counter() - start

        self.assertEqual(len(reports), 2)
        self.assertEqual([r.name for r in reports], ["inventory_scout", "order_scout"])
        # 串行需要 >= 0.4s，并行应约 0.2s（留足余量断言 < 0.35s）
        self.assertLess(elapsed, 0.35)

    def test_orchestrator_synthesize_combines_reports(self) -> None:
        """主 Agent 仅基于 2 份精炼战报产出综合结论，且静态系统提示词位于第 0 位。"""
        llm = ParallelFakeLLM()
        orch = SubagentOrchestrator(llm)
        spec_inv = SubagentSpec(name="inventory_scout", system_prompt="你是库存盘点专家", tool_executor=lambda n, a: {"success": True, "data": {"stock": 11}})
        spec_ord = SubagentSpec(name="order_scout", system_prompt="你是订单巡检专家", tool_executor=lambda n, a: {"success": True, "data": {"order_id": 1}})

        reports = orch.run_parallel([(spec_inv, "查显示器"), (spec_ord, "查订单 1")])
        final = orch.synthesize("给我一份库存与订单巡检总结", reports)

        self.assertIn("补货", final)
        sent_msgs = llm.synthesis_inputs[0]
        self.assertEqual(sent_msgs[0]["role"], "system")
        self.assertIn("inventory_scout", sent_msgs[-1]["content"])
        self.assertIn("order_scout", sent_msgs[-1]["content"])


if __name__ == "__main__":
    unittest.main()