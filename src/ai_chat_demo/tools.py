import json

from ai_chat_demo.database import (
    get_order,
    check_inventory,
    create_order,
)

TOOL_FUNCTIONS = {
    "get_order": get_order,
    "check_inventory":check_inventory,
    "create_order":create_order
}

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "check_inventory",
            "description": "按商品名称查询当前库存数量",
            "parameters": {
                "type": "object",
                "properties": {
                    "product_name": {
                        "type": "string",
                        "description": "商品名称，例如：显示器",
                    }
                },
                "required": ["product_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_order",
            "description": "根据订单 ID 查询订单信息",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {
                        "type": "integer",
                        "description": "订单 ID",
                    }
                },
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_order",
            "description": "创建订单并扣减库存，数量超过库存时会失败",
            "parameters": {
                "type": "object",
                "properties": {
                    "product_name": {
                        "type": "string",
                        "description": "商品名称",
                    },
                    "quantity": {
                        "type": "integer",
                        "description": "购买数量",
                    }
                },
                "required": ["product_name", "quantity"],
            },
        },
    }
]

def execute_tool_function(function_name: str, args: str) -> dict:
    fun = TOOL_FUNCTIONS.get(function_name)

    if fun is None:
        return {
            "success": False,
            "error": f"函数 {function_name} 不存在",
        }

    try:
        params = json.loads(args)
        if not isinstance(params, dict):
            return{      
                "success": False,
                "error": "参数必须是一个 JSON 对象",
            }

        result = fun(**params)

        return {
            "success": True,
            "data": result,
        }

    except (json.JSONDecodeError, TypeError, ValueError) as e:
        return {
            "success": False,
            "error": str(e)
        }
    except Exception as e:
        return {
            "success": False,
            "error": f"未知错误: {str(e)}"
        }