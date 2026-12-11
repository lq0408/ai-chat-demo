"""阶段 A1 单元测试：零 API 费用验证原生 ReAct 循环、自纠错与 3 道核心护栏。"""

from dataclasses import dataclass, field
import json
import unittest
from typing import Any

from ai_chat_demo.agent.runner import AgentConfig, AgentRunner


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
    total_tokens: int


@dataclass
class FakeResponse:
    choices: list[FakeChoice]
    usage: FakeUsage = field(default_factory=lambda: FakeUsage(total_tokens=200))


class FakeLLM:
    """按预设剧本依次吐出响应的假模型，用于离线毫秒级单测。"""

    model = "fake-model"

    def __init__(self, responses: list[FakeResponse]) -> None:
        self._responses = list(responses)
        self.received_messages: list[list[dict[str, Any]]] = []

    def _create_with_retry(self, **kwargs: Any) -> FakeResponse:
        # 深拷贝记录每轮收到的消息，便于断言自纠错提示是否注入
        self.received_messages.append(json.loads(json.dumps(kwargs["messages"], ensure_ascii=False)))
        return self._responses.pop(0)


class TestAgentRunner(unittest.TestCase):
    def test_multi_step_react_completed(self) -> None:
        """正常多步：先查库存 -> 再下单 -> 输出最终回复。"""
        llm = FakeLLM(
            [
                FakeResponse(
                    choices=[
                        FakeChoice(
                            FakeMessage(
                                content="先帮用户查询显示器库存",
                                tool_calls=[
                                    FakeToolCall(
                                        id="call_1",
                                        function=FakeFunction("check_inventory", '{"product_name": "显示器"}'),
                                    )
                                ],
                            )
                        )
                    ]
                ),
                FakeResponse(
                    choices=[
                        FakeChoice(
                            FakeMessage(
                                content="库存充足，开始创建订单",
                                tool_calls=[
                                    FakeToolCall(
                                        id="call_2",
                                        function=FakeFunction(
                                            "create_order", '{"product_name": "显示器", "quantity": 1}'
                                        ),
                                    )
                                ],
                            )
                        )
                    ]
                ),
                FakeResponse(
                    choices=[FakeChoice(FakeMessage(content="已为您下单 1 台显示器，订单号 #101。"))]
                ),
            ]
        )

        def fake_executor(name: str, raw_args: str) -> dict[str, Any]:
            if name == "check_inventory":
                return {"success": True, "data": {"product": "显示器", "stock": 5}}
            if name == "create_order":
                return {"success": True, "data": {"order_id": 101}}
            return {"success": False, "error": "未知工具"}

        runner = AgentRunner(llm=llm, tools=[], tool_executor=fake_executor)
        res = runner.run("帮我买一台显示器")

        self.assertEqual(res.stop_reason, "completed")
        self.assertIn("#101", res.answer)
        self.assertEqual(len(res.steps), 3)
        self.assertEqual(res.steps[0].tool_name, "check_inventory")
        self.assertEqual(res.steps[1].tool_name, "create_order")
        self.assertEqual(res.total_tokens, 600)

    def test_self_correction_after_tool_error(self) -> None:
        """自纠错闭环：第 1 次参数错误 -> 注入反思提示 -> 第 2 次修正成功。"""
        llm = FakeLLM(
            [
                FakeResponse(
                    choices=[
                        FakeChoice(
                            FakeMessage(
                                tool_calls=[
                                    FakeToolCall(
                                        id="call_bad",
                                        function=FakeFunction("get_order", '{"order_id": "abc"}'),
                                    )
                                ]
                            )
                        )
                    ]
                ),
                FakeResponse(
                    choices=[
                        FakeChoice(
                            FakeMessage(
                                tool_calls=[
                                    FakeToolCall(
                                        id="call_good",
                                        function=FakeFunction("get_order", '{"order_id": 1}'),
                                    )
                                ]
                            )
                        )
                    ]
                ),
                FakeResponse(choices=[FakeChoice(FakeMessage(content="查到了，订单 #1 已发货。"))]),
            ]
        )

        def fake_executor(name: str, raw_args: str) -> dict[str, Any]:
            args = json.loads(raw_args)
            if not isinstance(args.get("order_id"), int):
                return {"success": False, "error": "order_id 必须是整数"}
            return {"success": True, "data": {"order_id": 1, "status": "已发货"}}

        runner = AgentRunner(llm=llm, tools=[], tool_executor=fake_executor)
        res = runner.run("查一下 1 号订单")

        self.assertEqual(res.stop_reason, "completed")
        self.assertFalse(res.steps[0].success)
        self.assertTrue(res.steps[1].success)
        # 验证第 2 轮喂给模型的 tool 消息里包含 _reflection_hint
        second_call_msgs = llm.received_messages[1]
        tool_msg = [m for m in second_call_msgs if m["role"] == "tool"][0]
        self.assertIn("_reflection_hint", tool_msg["content"])

    def test_repeat_call_circuit_breaker(self) -> None:
        """重复调用熔断：即使 JSON key 顺序不同，相同语义参数超限也会熔断。"""
        llm = FakeLLM(
            [
                FakeResponse(
                    choices=[
                        FakeChoice(
                            FakeMessage(
                                tool_calls=[
                                    FakeToolCall(
                                        id="c1",
                                        function=FakeFunction("create_order", '{"product_name":"键盘","quantity":1}'),
                                    )
                                ]
                            )
                        )
                    ]
                ),
                FakeResponse(
                    choices=[
                        FakeChoice(
                            FakeMessage(
                                tool_calls=[
                                    FakeToolCall(
                                        id="c2",
                                        function=FakeFunction("create_order", '{"quantity":1,"product_name":"键盘"}'),
                                    )
                                ]
                            )
                        )
                    ]
                ),
            ]
        )

        runner = AgentRunner(
            llm=llm,
            tools=[],
            tool_executor=lambda n, a: {"success": False, "error": "库存不足"},
            config=AgentConfig(max_repeat_calls=1),
        )
        res = runner.run("买键盘")

        self.assertEqual(res.stop_reason, "repeat_loop")
        self.assertIn("熔断", res.answer)

    def test_max_steps_guardrail(self) -> None:
        """最大步数护栏：一直调不同工具超过 max_steps 自动停止。"""
        llm = FakeLLM(
            [
                FakeResponse(
                    choices=[
                        FakeChoice(
                            FakeMessage(
                                tool_calls=[
                                    FakeToolCall(id=f"c{i}", function=FakeFunction("get_order", f'{{"order_id": {i}}}'))
                                ]
                            )
                        )
                    ]
                )
                for i in range(1, 5)
            ]
        )
        runner = AgentRunner(
            llm=llm,
            tools=[],
            tool_executor=lambda n, a: {"success": True, "data": {}},
            config=AgentConfig(max_steps=2),
        )
        res = runner.run("一直查订单")

        self.assertEqual(res.stop_reason, "max_steps")
        self.assertEqual(len(res.steps), 2)

    def test_token_budget_guardrail(self) -> None:
        """Token 预算护栏：累计 Token 超出预算立即中止。"""
        llm = FakeLLM(
            [
                FakeResponse(
                    choices=[
                        FakeChoice(
                            FakeMessage(
                                tool_calls=[
                                    FakeToolCall(id="c1", function=FakeFunction("get_order", '{"order_id": 1}'))
                                ]
                            )
                        )
                    ],
                    usage=FakeUsage(total_tokens=900),
                )
            ]
        )
        runner = AgentRunner(
            llm=llm,
            tools=[],
            tool_executor=lambda n, a: {"success": True, "data": {}},
            config=AgentConfig(max_total_tokens=500),
        )
        res = runner.run("查订单")

        self.assertEqual(res.stop_reason, "token_budget")
        self.assertEqual(res.total_tokens, 900)


if __name__ == "__main__":
    unittest.main()