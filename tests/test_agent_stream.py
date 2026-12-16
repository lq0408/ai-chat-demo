"""v2.2 单元测试：验证 Multi-Agent SSE 事件流的节点顺序、HITL 中断事件与异常兜底。"""

import asyncio
import unittest
from typing import Any

from ai_chat_demo.agent.graph import build_agent_graph
from ai_chat_demo.agent.routes import stream_graph_events


class FakeStreamLLM:
    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)

    def chat_normal(self, messages: list[dict[str, Any]], response_format=None) -> str:
        return self._replies.pop(0)


class BrokenLLM:
    def chat_normal(self, messages: list[dict[str, Any]], response_format=None) -> str:
        raise RuntimeError("模拟模型超时")


async def _collect_events(graph: Any, payload: dict[str, Any], thread_id: str) -> list[dict[str, Any]]:
    return [ev async for ev in stream_graph_events(graph, payload, thread_id)]


class TestAgentStream(unittest.TestCase):
    def test_stream_rag_normal_sequence(self) -> None:
        """正常路由：事件顺序应为 start -> node_done(supervisor) -> node_done(rag_expert) -> final。"""
        llm = FakeStreamLLM(['{"route": "rag", "reason": "查制度"}'])
        graph = build_agent_graph(
            llm=llm,
            rag_fn=lambda q: {"answer": "支持 7 天退货", "sources": [{"doc_id": "p.md"}]},
        )
        events = asyncio.run(
            _collect_events(graph, {"user_input": "退换货政策是什么"}, "stream-rag-1")
        )
        types = [e["type"] for e in events]
        self.assertEqual(types, ["start", "node_done", "node_done", "final"])
        self.assertEqual(events[1]["node"], "supervisor")
        self.assertEqual(events[2]["node"], "rag_expert")
        self.assertIn("7 天退货", events[-1]["answer"])

    def test_stream_business_hitl_interrupt_event(self) -> None:
        """高危下单：流式推送 supervisor -> business_plan -> interrupt（绝不推送 final）。"""
        llm = FakeStreamLLM(
            [
                '{"route": "business", "reason": "下单"}',
                '{"needs_approval": true, "action": "create_order", "product_name": "显示器", "quantity": 1, "reason": "需人工确认"}',
            ]
        )
        graph = build_agent_graph(llm=llm)
        events = asyncio.run(
            _collect_events(graph, {"user_input": "买 1 台显示器"}, "stream-hitl-1")
        )
        types = [e["type"] for e in events]
        self.assertEqual(types, ["start", "node_done", "node_done", "interrupt"])
        self.assertEqual(events[-1]["pending_action"]["action"], "create_order")

    def test_stream_error_event_on_exception(self) -> None:
        """模型异常时必须推送 error 事件而不是静默中断。"""
        graph = build_agent_graph(llm=BrokenLLM())
        events = asyncio.run(
            _collect_events(graph, {"user_input": "你好"}, "stream-err-1")
        )
        self.assertEqual(events[0]["type"], "start")
        self.assertEqual(events[-1]["type"], "error")
        self.assertIn("模拟模型超时", events[-1]["message"])


if __name__ == "__main__":
    unittest.main()