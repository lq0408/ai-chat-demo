"""阶段 A2 单元测试：零 API 费用验证 LangGraph 多 Agent 路由 + HITL 暂停与恢复。"""

from dataclasses import dataclass, field
import json
import unittest
from typing import Any

from langgraph.types import Command

from ai_chat_demo.agent.graph import build_agent_graph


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
class FakeUsage:
    total_tokens: int = 100


@dataclass
class FakeResponse:
    choices: list[FakeChoice]
    usage: FakeUsage = field(default_factory=FakeUsage)


class FakeGraphLLM:
    """同时支持 chat_normal（给 Supervisor/Plan）和 _create_with_retry（给 A1 AgentRunner）。"""

    model = "fake-graph-model"

    def __init__(
        self,
        normal_replies: list[str] | None = None,
        tool_responses: list[FakeResponse] | None = None,
    ) -> None:
        self._normal = list(normal_replies or [])
        self._tools = list(tool_responses or [])

    def chat_normal(self, messages: list[dict[str, Any]], response_format=None) -> str:
        return self._normal.pop(0)

    def _create_with_retry(self, **kwargs: Any) -> FakeResponse:
        return self._tools.pop(0)


class TestAgentGraph(unittest.TestCase):
    def test_route_to_rag_expert(self) -> None:
        llm = FakeGraphLLM(
            normal_replies=['{"route": "rag", "reason": "询问退换货政策"}']
        )
        graph = build_agent_graph(
            llm=llm,
            rag_fn=lambda q: {"answer": "支持 7 天无理由退货 [片段1]", "sources": [{"doc_id": "policy.md"}]},
        )
        res = graph.invoke(
            {"user_input": "你们的退换货政策是什么？"},
            {"configurable": {"thread_id": "t_rag"}},
        )
        self.assertEqual(res["route"], "rag")
        self.assertIn("7 天无理由", res["answer"])
        self.assertNotIn("__interrupt__", res)

    def test_route_to_analysis_with_dataset_id(self) -> None:
        """携带 dataset_id 时直接命中分析专家，甚至省掉一次 Supervisor LLM 调用。"""
        llm = FakeGraphLLM(normal_replies=[])
        graph = build_agent_graph(
            llm=llm,
            analysis_fn=lambda ds, q: {"success": True, "report": f"数据集 {ds} 分析完成：华东第一"},
        )
        res = graph.invoke(
            {"user_input": "按地区统计销售额", "dataset_id": "ds_001"},
            {"configurable": {"thread_id": "t_analysis"}},
        )
        self.assertEqual(res["route"], "analysis")
        self.assertIn("华东第一", res["answer"])

    def test_route_to_general_expert(self) -> None:
        llm = FakeGraphLLM(
            normal_replies=[
                '{"route": "general", "reason": "普通打招呼"}',
                "你好！我可以帮你查知识库、查库存下单或分析数据。",
            ]
        )
        graph = build_agent_graph(llm=llm)
        res = graph.invoke(
            {"user_input": "你好呀"},
            {"configurable": {"thread_id": "t_gen"}},
        )
        self.assertEqual(res["route"], "general")
        self.assertIn("你好", res["answer"])

    def test_business_readonly_runs_without_approval(self) -> None:
        """只读查库存不触发审批，直接走 A1 AgentRunner 完成。"""
        llm = FakeGraphLLM(
            normal_replies=[
                '{"route": "business", "reason": "查库存"}',
                '{"needs_approval": false, "action": "readonly_query", "reason": "只读"}',
            ],
            tool_responses=[
                FakeResponse(
                    choices=[
                        FakeChoice(
                            FakeMessage(
                                tool_calls=[
                                    FakeToolCall("c1", FakeFunction("check_inventory", '{"product_name": "显示器"}'))
                                ]
                            )
                        )
                    ]
                ),
                FakeResponse(choices=[FakeChoice(FakeMessage(content="显示器当前库存 12 台。"))]),
            ],
        )
        graph = build_agent_graph(
            llm=llm,
            tool_executor=lambda n, a: {"success": True, "data": {"stock": 12}},
        )
        res = graph.invoke(
            {"user_input": "查一下显示器还有几台库存"},
            {"configurable": {"thread_id": "t_readonly"}},
        )
        self.assertNotIn("__interrupt__", res)
        self.assertIn("12 台", res["answer"])

    def test_business_create_order_interrupt_and_approve(self) -> None:
        """高危下单触发 interrupt() 暂停 -> 人工批准 -> 真正调用 create_order。"""
        executed_calls: list[tuple[str, dict[str, Any]]] = []

        def spy_executor(name: str, raw_args: str) -> dict[str, Any]:
            args = json.loads(raw_args)
            executed_calls.append((name, args))
            return {"success": True, "data": {"ok": True, "order_id": 99, "remaining_stock": 11}}

        llm = FakeGraphLLM(
            normal_replies=[
                '{"route": "business", "reason": "用户要下单"}',
                '{"needs_approval": true, "action": "create_order", "product_name": "显示器", "quantity": 2, "reason": "下单扣库存"}',
            ]
        )
        graph = build_agent_graph(llm=llm, tool_executor=spy_executor)
        cfg = {"configurable": {"thread_id": "t_approve"}}

        # 第 1 步：触发暂停，此时 create_order 绝对不能被执行
        paused = graph.invoke({"user_input": "帮我买 2 台显示器"}, cfg)
        self.assertIn("__interrupt__", paused)
        self.assertEqual(len(executed_calls), 0)

        # 第 2 步：人工批准，从断点恢复并真正落库
        resumed = graph.invoke(Command(resume={"approved": True, "comment": "同意采购"}), cfg)
        self.assertNotIn("__interrupt__", resumed)
        self.assertEqual(len(executed_calls), 1)
        self.assertEqual(executed_calls[0], ("create_order", {"product_name": "显示器", "quantity": 2}))
        self.assertIn("下单成功", resumed["answer"])

    def test_business_create_order_interrupt_and_reject(self) -> None:
        """高危下单触发 interrupt() 暂停 -> 人工拒绝 -> 安全取消且不调用 create_order。"""
        executed_calls: list[str] = []
        llm = FakeGraphLLM(
            normal_replies=[
                '{"route": "business", "reason": "用户要下单"}',
                '{"needs_approval": true, "action": "create_order", "product_name": "显示器", "quantity": 50, "reason": "大额下单"}',
            ]
        )
        graph = build_agent_graph(
            llm=llm,
            tool_executor=lambda n, a: executed_calls.append(n) or {"success": True},
        )
        cfg = {"configurable": {"thread_id": "t_reject"}}

        paused = graph.invoke({"user_input": "帮我买 50 台显示器"}, cfg)
        self.assertIn("__interrupt__", paused)

        resumed = graph.invoke(Command(resume={"approved": False, "comment": "预算超标"}), cfg)
        self.assertNotIn("__interrupt__", resumed)
        self.assertEqual(len(executed_calls), 0)
        self.assertIn("取消操作", resumed["answer"])
        self.assertIn("预算超标", resumed["answer"])


if __name__ == "__main__":
    unittest.main()