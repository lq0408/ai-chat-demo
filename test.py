
from main import OrderInfo

valid_json = """
{
    "product": "显示器",
    "quantity": 10,
    "delivery_city": "上海",
    "delivery_date": "2026-10-12"
}
"""

print("测试合法 JSON：")
order = OrderInfo.model_validate_json(valid_json)
print(order)
print("日期类型：", type(order.delivery_date))

print("\n测试非法 JSON：")
try:
    OrderInfo.model_validate_json("{bad json}")
except Exception as e:
    print(type(e).__name__)
    print(e)

print("\n测试无效数量：")
invalid_quantity_json = """
{
    "product": "显示器",
    "quantity": 0,
    "delivery_city": "上海",
    "delivery_date": "2026-10-12"
}
"""

try:
    OrderInfo.model_validate_json(invalid_quantity_json)
except Exception as e:
    print(type(e).__name__)
    print(e)
