"""阶段 A3 协议集成测试：真实启动 MCP Server 子进程，验证动态工具发现、调用、白名单与资源读取。"""

import unittest

from ai_chat_demo.mcp_bridge import McpStdioBridge


class TestMcpBridge(unittest.TestCase):
    def test_list_tools_and_openai_schema_conversion(self) -> None:
        """启动真实 MCP Server，验证动态发现全部 3 个工具并正确转为 OpenAI Schema。"""
        with McpStdioBridge.for_business_server() as bridge:
            names = {t["function"]["name"] for t in bridge.openai_tools}
            self.assertEqual(names, {"check_inventory", "get_order", "create_order"})

            inv_schema = next(
                t for t in bridge.openai_tools if t["function"]["name"] == "check_inventory"
            )
            self.assertEqual(inv_schema["type"], "function")
            self.assertIn("product_name", inv_schema["function"]["parameters"]["properties"])

    def test_call_tool_over_real_mcp_stdio(self) -> None:
        """通过真实 JSON-RPC over stdio 调用 check_inventory，以及验证非法参数容错。"""
        with McpStdioBridge.for_business_server() as bridge:
            ok_res = bridge.execute_tool("check_inventory", '{"product_name": "显示器"}')
            self.assertTrue(ok_res["success"])
            self.assertTrue(ok_res["data"]["ok"])
            self.assertEqual(ok_res["data"]["product"]["name"], "显示器")

            bad_json = bridge.execute_tool("check_inventory", "not-a-json")
            self.assertFalse(bad_json["success"])
            self.assertIn("JSON", bad_json["error"])

    def test_allowed_tools_whitelist_blocks_write_tool(self) -> None:
        """最小权限验证：只放行只读工具时，create_order 既不暴露也禁止调用。"""
        with McpStdioBridge.for_business_server(
            allowed_tools={"check_inventory", "get_order"}
        ) as bridge:
            names = {t["function"]["name"] for t in bridge.openai_tools}
            self.assertEqual(names, {"check_inventory", "get_order"})

            denied = bridge.execute_tool(
                "create_order", '{"product_name": "显示器", "quantity": 1}'
            )
            self.assertFalse(denied["success"])
            self.assertIn("权限拒绝", denied["error"])

    def test_read_catalog_resource(self) -> None:
        """读取 MCP Resource（business://catalog），验证 Tools 与 Resources 双原语。"""
        with McpStdioBridge.for_business_server() as bridge:
            catalog = bridge.read_resource("business://catalog")
            self.assertIn("显示器", catalog)
            self.assertIn("键盘", catalog)


if __name__ == "__main__":
    unittest.main()