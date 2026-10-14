
from main import OrderInfo, llm

schema = OrderInfo.model_json_schema()
schema["additionalProperties"] = False

response_format = {
    "type": "json_object",
    "schema": {
        "type": "object",
        "properties": {
            "product": {"type": "string"},
            "quantity": {"type": "integer"},
            "delivery_city": {"type": "string"},
            "delivery_date": {"type": "string"},
        },
        "required": [
            "product",
            "quantity",
            "delivery_city",
            "delivery_date",
        ],
    },
}


messages = [
    {
    "role": "system",
    "content": (
        "请从用户输入中提取订单信息，只输出 JSON 对象。"
        "必须使用以下四个字段，字段名不能修改："
        "product（产品名称）、quantity（数量）、"
        "delivery_city（交付城市）、delivery_date（交付日期）。"
        "不要添加其他字段，不确定的信息不要编造。"
    ),},
    {
        "role": "user",
        "content": "我要买3台显示器，送到上海，交付日期是2026-10-20。",
    },
]
print("发送给模型的 response_format：")
print(response_format)
result = llm.chat_normal(
    messages
)

print("模型返回：")
print(result)

# 再用 Pydantic 校验模型输出
try:
    order = OrderInfo.model_validate_json(result)
    print("\nPydantic 校验通过：")
    print(order)
except Exception as e:
    print("\nPydantic 校验未通过：")
    print(e)
