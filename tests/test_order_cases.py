
import json
from main import llm, OrderInfo

test_cases = [
    "买3台显示器，送到上海，交付日期是2026-10-20。",
    "订购5个键盘，送到北京，交付日期是2026-11-05。",
    "我要2台笔记本电脑，送到深圳，交付日期是2026-12-01。",
    "购买10个鼠标，送到杭州，交付日期是2026-10-25。",
    "订购1台打印机，送到成都，交付日期是2026-11-15。",
    "买0台显示器，送到上海，交付日期是2026-10-20。",
    "买3台显示器，交付日期是2026-10-20。",
    "买4个键盘，送到南京。",
    "我要买两台笔记本电脑，下周送到广州。",
    "买6台显示器，送到上海，交付日期是2026-13-40。",
]

expected_valid = [
    True,   # 1. 完整的显示器订单
    True,   # 2. 完整的键盘订单
    True,   # 3. 完整的笔记本电脑订单
    True,   # 4. 完整的鼠标订单
    True,   # 5. 完整的打印机订单
    False,  # 6. 数量为 0
    False,  # 7. 缺少交付城市
    False,  # 8. 缺少交付日期
    False,  # 9. 当前程序未能解析“下周”
    False,  # 10. 非法日期
]

expected_orders = [
    {
        "product": "显示器",
        "quantity": 3,
        "delivery_city": "上海",
        "delivery_date": "2026-10-20",
    },
    {
        "product": "键盘",
        "quantity": 5,
        "delivery_city": "北京",
        "delivery_date": "2026-11-05",
    },
    {
        "product": "笔记本电脑",
        "quantity": 2,
        "delivery_city": "深圳",
        "delivery_date": "2026-12-01",
    },
    {
        "product": "鼠标",
        "quantity": 10,
        "delivery_city": "杭州",
        "delivery_date": "2026-10-25",
    },
    {
        "product": "打印机",
        "quantity": 1,
        "delivery_city": "成都",
        "delivery_date": "2026-11-15",
    },
]

SYSTEM_PROMPT = """
你是订单信息提取助手。
只输出 JSON，不要输出解释或 Markdown。
字段必须严格使用：
product：产品名称，字符串
quantity：数量，整数
delivery_city：交付城市，字符串
delivery_date：交付日期，YYYY-MM-DD 格式的字符串
不要更改字段名，不要编造缺失信息。
如果用户信息缺失或无法确定，请将相应字段设为空字符串。
"""

# 统计测试结果
passed = 0
validation_passed = 0

for index, case in enumerate(test_cases, start=1):
    expected = expected_valid[index - 1]

    print(f"\n--- 测试 {index}/10 ---")
    print("输入：", case)
    print("预期：", "校验通过" if expected else "校验拒绝")

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": case},
    ]

    result = llm.chat_normal(messages)
    print("模型返回：", result)

    # API 错误不是有效的订单校验结果
    if result.startswith(("网络/限流异常:", "API错误:", "认证错误:")):
        print("测试判定：未完成（API 调用失败，需要重试）")
        continue

    try:
        data = json.loads(result)
        order = OrderInfo.model_validate(data)

        actual = True
        validation_passed += 1

        print("实际：Pydantic 校验通过")
        print(order)

        # 前 5 条有效订单：进一步比较字段内容
        if index <= 5:
            expected_order = expected_orders[index - 1]
            actual_order = order.model_dump(mode="json")

            mismatches = []

            for field, expected_value in expected_order.items():
                actual_value = actual_order[field]

                if actual_value != expected_value:
                    mismatches.append(
                        f"{field}: 预期={expected_value!r}, "
                        f"实际={actual_value!r}"
                    )

            if mismatches:
                actual = False
                print("字段内容错误：")
                for mismatch in mismatches:
                    print(" -", mismatch)
            else:
                print("字段内容比较：全部正确")

    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        actual = False

        print("实际：未通过校验")
        print(exc)

    # 判断结构校验及字段正确性是否符合预期
    if actual == expected:
        passed += 1
        print("测试判定：通过")
    else:
        print("测试判定：失败（实际结果与预期不一致）")

print(f"\n测试结束：{passed}/{len(test_cases)} 个测试用例通过")
print(f"Pydantic 实际校验通过：{validation_passed}/{len(test_cases)}")


