"""v2.1 单元测试：验证 Token 估算、工具大输出裁剪、滚动压缩与 tool_calls 原子边界保护。"""

import unittest
from typing import Any

from ai_chat_demo.agent.context_manager import (
    SUMMARY_PREFIX,
    CompactionConfig,
    ContextCompactor,
    estimate_messages_tokens,
    truncate_tool_output,
)


class FakeSummaryLLM:
    def __init__(self, summary: str = "1. 目标：查库存并下单。\n2. 事实：显示器库存12。") -> None:
        self.summary = summary
        self.calls: list[str] = []

    def chat_normal(self, messages: list[dict[str, Any]], response_format=None) -> str:
        self.calls.append(messages[-1]["content"])
        return self.summary


class TestContextManager(unittest.TestCase):
    def test_estimate_tokens_mixed_language(self) -> None:
        msgs = [
            {"role": "system", "content": "你是企业助手"},
            {"role": "user", "content": "hello world " * 20},
        ]
        tokens = estimate_messages_tokens(msgs)
        self.assertGreater(tokens, 50)

    def test_truncate_tool_output_keeps_head_and_tail(self) -> None:
        big = "HEADER_START_" + ("x" * 3000) + "_TAIL_END"
        trimmed = truncate_tool_output(big, max_chars=500)
        self.assertLess(len(trimmed), 650)
        self.assertIn("HEADER_START_", trimmed)
        self.assertIn("_TAIL_END", trimmed)
        self.assertIn("已裁剪", trimmed)

    def test_no_compaction_when_under_budget(self) -> None:
        llm = FakeSummaryLLM()
        compactor = ContextCompactor(llm, CompactionConfig(max_context_tokens=5000))
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "你好"},
            {"role": "assistant", "content": "你好！"},
        ]
        out, stats = compactor.compact_if_needed(msgs)
        self.assertFalse(stats.triggered)
        self.assertEqual(out, msgs)
        self.assertEqual(len(llm.calls), 0)

    def test_compaction_preserves_system_and_recent_messages(self) -> None:
        llm = FakeSummaryLLM("压缩后的核心事实：用户预算 5000 元。")
        compactor = ContextCompactor(
            llm, CompactionConfig(max_context_tokens=500, keep_recent_messages=2)
        )
        msgs = [{"role": "system", "content": "固定系统提示词"}]
        for i in range(10):
            msgs.append({"role": "user", "content": f"第 {i} 轮长问题：" + ("测试内容" * 40)})
            msgs.append({"role": "assistant", "content": f"第 {i} 轮长回复：" + ("回复内容" * 40)})

        out, stats = compactor.compact_if_needed(msgs)
        self.assertTrue(stats.triggered)
        self.assertLess(stats.tokens_after, stats.tokens_before)
        # 原始 system prompt 必须原封不动留在第 0 位
        self.assertEqual(out[0], {"role": "system", "content": "固定系统提示词"})
        # 第 1 位是压缩摘要
        self.assertTrue(out[1]["content"].startswith(SUMMARY_PREFIX))
        # 最后 2 条近期消息原样保留
        self.assertEqual(out[-2:], msgs[-2:])

    def test_tool_call_group_is_never_split(self) -> None:
        """最关键边界测试：绝不允许保留段以孤立的 role='tool' 开头！"""
        llm = FakeSummaryLLM("早期摘要")
        compactor = ContextCompactor(
            llm, CompactionConfig(max_context_tokens=500, keep_recent_messages=2)
        )
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "早期闲聊" * 150},
            {"role": "assistant", "content": "早期回复" * 150},
            # 下面是一组完整的 1 assistant + 2 tool 原子调用链
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {"id": "c1", "type": "function", "function": {"name": "check_inventory", "arguments": "{}"}},
                    {"id": "c2", "type": "function", "function": {"name": "get_order", "arguments": "{}"}},
                ],
            },
            {"role": "tool", "tool_call_id": "c1", "content": '{"stock": 10}'},
            {"role": "tool", "tool_call_id": "c2", "content": '{"order_id": 1}'},
        ]

        out, stats = compactor.compact_if_needed(msgs)
        self.assertTrue(stats.triggered)
        # 保留段的第一条消息（out[2]）绝不能是 role='tool'，而必须是那条 assistant(tool_calls)
        self.assertEqual(out[2]["role"], "assistant")
        self.assertTrue(out[2].get("tool_calls"))
        self.assertEqual(out[3]["role"], "tool")
        self.assertEqual(out[4]["role"], "tool")

    def test_incremental_recompaction_merges_old_summary(self) -> None:
        """二次压缩时，旧摘要会随新溢出的消息一起交给 LLM 合并，避免产生多条重复摘要。"""
        llm = FakeSummaryLLM("合并后的最新摘要")
        compactor = ContextCompactor(
            llm, CompactionConfig(max_context_tokens=500, keep_recent_messages=2)
        )
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "system", "content": f"{SUMMARY_PREFIX}第一版旧摘要"},
            {"role": "user", "content": "新增的长对话" * 180},
            {"role": "assistant", "content": "新增的长回复" * 180},
            {"role": "user", "content": "最新问题"},
            {"role": "assistant", "content": "最新回复"},
        ]

        out, stats = compactor.compact_if_needed(msgs)
        self.assertTrue(stats.triggered)
        self.assertIn("第一版旧摘要", llm.calls[0])
        summary_msgs = [m for m in out if str(m.get("content", "")).startswith(SUMMARY_PREFIX)]
        self.assertEqual(len(summary_msgs), 1)


if __name__ == "__main__":
    unittest.main()