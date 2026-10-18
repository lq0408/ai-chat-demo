import json
import unittest
from unittest.mock import patch

import main


class TestStructuredOutputLesson6(unittest.TestCase):
    """Structured Output 第 6 课：异常处理验收"""

    def setUp(self):
        # 模拟模型返回合法订单
        self.valid_json = json.dumps({
            "product": "显示器",
            "quantity": 10,
            "delivery_city": "上海",
            "delivery_date": "2026-10-20",
        }, ensure_ascii=False)

    def test_1_valid_order(self):
        """合法订单应返回格式化 JSON"""
        with patch.object(
            main.llm, "chat_normal", return_value=self.valid_json
        ):
            result = main.extract_json_handler("我要买10台显示器，送到上海")

        data = json.loads(result)
        self.assertEqual(data["product"], "显示器")
        self.assertEqual(data["quantity"], 10)
        self.assertEqual(data["delivery_city"], "上海")
        print("通过：合法订单")

    def test_2_invalid_json(self):
        """非法 JSON 应返回格式异常提示"""
        with patch.object(
            main.llm, "chat_normal", return_value='{"product":'
        ):
            result = main.extract_json_handler("测试非法 JSON")

        self.assertIn("格式异常", result)
        print("通过：非法 JSON")

    def test_3_quantity_zero(self):
        """quantity=0 应被 Pydantic 拦截"""
        invalid_order = json.dumps({
            "product": "显示器",
            "quantity": 0,
            "delivery_city": "上海",
            "delivery_date": "2026-10-20",
        })

        with patch.object(
            main.llm, "chat_normal", return_value=invalid_order
        ):
            result = main.extract_json_handler("测试数量为零")

        self.assertIn("校验失败", result)
        print("通过：quantity=0")

    def test_4_api_exception(self):
        """模型 API 调用失败应返回友好提示"""
        with patch.object(
            main.llm,
            "chat_normal",
            side_effect=RuntimeError("模拟 API 故障"),
        ):
            result = main.extract_json_handler("测试 API 异常")

        self.assertIn("AI服务暂不可用，请稍后重试。", result)
        self.assertNotIn("Traceback", result)
        print("通过：API 异常")

    def test_5_missing_field(self):
        """缺少必填字段应被 Pydantic 拦截"""
        missing_field = json.dumps({
            "product": "显示器",
            "quantity": 10,
            "delivery_city": "上海",
            # 故意不提供 delivery_date
        })

        with patch.object(
            main.llm, "chat_normal", return_value=missing_field
        ):
            result = main.extract_json_handler("测试缺失字段")

        self.assertIn("校验失败", result)
        print("通过：缺少必填字段")


if __name__ == "__main__":
    unittest.main(verbosity=2)
