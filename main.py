import os
import json
from datetime import date, datetime

import gradio as gr
from dotenv import load_dotenv
from fastapi import FastAPI
from ai_chat_demo.llm_client import Llmclient
from pydantic import BaseModel, Field, ValidationError


load_dotenv(encoding="utf-8")  # Load environment variables from a .env file

app = FastAPI(title="AI Chat Demo")
llm = Llmclient()

def chat_stream_wrapper(message: str, history: list):
    messages = []
    for user_text,assistant_text,*_ in history:
        messages.append({"role": "user", "content": user_text})
        messages.append({"role": "assistant", "content": assistant_text})
    messages.append({"role": "user", "content": message})
    
    partial_text = ""
    for chunk in llm.chat_stream(messages):
        partial_text += chunk
        yield partial_text

def extract_json_handler(input_text: str):
    messages = [
        {
            "role": "system",
            "content": f"""
            你是一个订单信息提取助手。
            请从用户输入中提取订单信息，并且只返回合法 JSON。
            不要输出 Markdown 代码块或其他解释。

            JSON 必须包含以下字段：
            - product: 商品名称，字符串
            - quantity: 商品数量，正整数
            - delivery_city: 配送城市，字符串
            - delivery_date: 配送日期，字符串，格式为 yyyy-MM-dd。若用户未指定年份，使用当前年份 {datetime.now().year}

            示例：
            {{
                "product": "显示器",
                "quantity": 10,
                "delivery_city": "上海",
                "delivery_date": "2026-10-12"
            }}
            """
        },
        {
            "role": "user",
            "content": input_text
        }
    ]
    try:
        result = llm.chat_normal(messages, response_format={"type": "json_object"})
        order = OrderInfo.model_validate_json(result)  # Validate the JSON against the Pydantic model
        return order.model_dump_json(indent=2)
    except ValidationError as e:
        errors = e.errors()

        if any(err['type'] == 'json_invalid' for err in errors):
            return f"模型输出格式异常，请重试。"

        details = ";".join(f"{'.'.join(str(x) for x in err['loc'])} : {err['msg']}" for err in errors)

        return f"订单数据校验失败: {details}"
    except Exception as e:
        return f"AI服务暂不可用，请稍后重试。"

with gr.Blocks() as demo:
    gr.Markdown("AI应用工程师1-2周demo")
    with gr.Tabs():
        with gr.TabItem("普通对话"):
            gr.ChatInterface(
                fn=chat_stream_wrapper,
                title="对话助手",
                description="带异常捕获、自动重试"
            )
        with gr.TabItem("结构化输出"):
            text_in = gr.Textbox(label="输入文本", lines=6, placeholder="例如：张三，电话13800138000，住在北京市朝阳区")
            text_out = gr.Textbox(label="输出JSON", lines=8)
            btn = gr.Button("提取信息")
            btn.click(fn=extract_json_handler, inputs=text_in, outputs=text_out)

#订单模型
class OrderInfo(BaseModel):
    product : str = Field(min_length = 1, description = "产品名称不能为空")
    quantity : int = Field(gt = 0, description = "数量必须大于0")
    delivery_city : str = Field(min_length = 1, description = "交付城市不能为空")
    delivery_date : date

app = gr.mount_gradio_app(app, demo, path="/")  # Mount the Gradio app to the FastAPI app

#第一个初始demo
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)  # Run the FastAPI app with Uvicorn