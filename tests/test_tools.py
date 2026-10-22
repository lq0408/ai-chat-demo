import unittest
from pathlib import Path
import ai_chat_demo.database as db
from ai_chat_demo.tools import execute_tool_function


class TestTools(unittest.TestCase):
    """工具调用测试。每个用例用独立的临时库，互不干扰。"""

    def setUp(self):
        self.tmp_db = Path("data/test_tools.db")
        if self.tmp_db.exists():
            self.tmp_db.unlink()
        self._orig_path = db.DB_PATH
        db.DB_PATH = self.tmp_db
        db.init_db()

    def tearDown(self):
        db.DB_PATH = self._orig_path
        if self.tmp_db.exists():
            self.tmp_db.unlink()

    # --- 1. 工具名与 Schema 一致性（最高优先级）---
    def test_01_schema_matches_functions(self):
        from ai_chat_demo.tools import TOOL_SCHEMAS, TOOL_FUNCTIONS
        schema_names = {s["function"]["name"] for s in TOOL_SCHEMAS}
        self.assertEqual(schema_names, set(TOOL_FUNCTIONS))

    # --- 2-4. 查询类 ---
    def test_02_check_inventory_ok(self):
        r = execute_tool_function("check_inventory", '{"product_name":"显示器"}')
        self.assertTrue(r["success"])
        self.assertTrue(r["data"]["ok"])

    def test_03_check_inventory_not_exist(self):
        r = execute_tool_function("check_inventory", '{"product_name":"不存在的东西"}')
        self.assertTrue(r["success"])          # 工具本身执行成功
        self.assertFalse(r["data"]["ok"])      # 但业务结果是失败

    def test_04_get_order_ok(self):
        execute_tool_function("create_order", '{"product_name":"显示器","quantity":2}')
        r = execute_tool_function("get_order", '{"order_id":1}')
        self.assertTrue(r["data"]["ok"])

    # --- 5-6. 创建类 ---
    def test_05_create_order_ok(self):
        r = execute_tool_function("create_order", '{"product_name":"键盘","quantity":1}')
        self.assertTrue(r["data"]["ok"])
        self.assertIn("order_id", r["data"])

    def test_06_create_order_deducts_stock(self):
        before = db.check_inventory("鼠标")["product"]["stock"]
        execute_tool_function("create_order", '{"product_name":"鼠标","quantity":3}')
        after = db.check_inventory("鼠标")["product"]["stock"]
        self.assertEqual(before - 3, after)

    # --- 7-8. 边界类 ---
    def test_07_create_order_insufficient_stock(self):
        r = execute_tool_function("create_order", '{"product_name":"显示器","quantity":9999}')
        self.assertFalse(r["data"]["ok"])
        self.assertIn("库存不足", r["data"]["error"])

    def test_08_insufficient_stock_rolls_back(self):
        before = db.check_inventory("显示器")["product"]["stock"]
        execute_tool_function("create_order", '{"product_name":"显示器","quantity":9999}')
        after = db.check_inventory("显示器")["product"]["stock"]
        self.assertEqual(before, after)      # 失败不能扣库存

    # --- 9-10. 异常入参 ---
    def test_09_unknown_tool(self):
        r = execute_tool_function("no_such_tool", "{}")
        self.assertFalse(r["success"])
        self.assertIn("不存在", r["error"])

    def test_10_invalid_json_args(self):
        r = execute_tool_function("check_inventory", "{not json")
        self.assertFalse(r["success"])