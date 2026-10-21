
from ai_chat_demo.tools import execute_tool_function

arguments = '{"order_id": 1}'

result = execute_tool_function("get_order", arguments)

print(result)
