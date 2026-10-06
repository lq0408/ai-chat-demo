import os
import gradio as gr
from dotenv import load_dotenv
from fastapi import FastAPI
from llm_client import Llmclient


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
    """结构化输出：自由文本提取信息返回JSON"""
    prompt = f"""
    你是信息提取助手，请从用户输入文本中提取信息，严格只输出JSON，不要多余解释、不要markdown标记。
    输入内容：
    {input_text}

    输出格式示例：
    {{
        "name":"",
        "phone":"",
        "address":""
    }}
    """
    messages = [{"role": "user", "content": prompt}]
    result = llm.chat_normal(messages)
    return result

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


app = gr.mount_gradio_app(app, demo, path="/")  # Mount the Gradio app to the FastAPI app

#第一个初始demo
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)  # Run the FastAPI app with Uvicorn