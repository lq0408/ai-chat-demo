import os
import gradio as gr
from openai import OpenAI
from dotenv import load_dotenv
from fastapi import FastAPI


load_dotenv(encoding="utf-8")  # Load environment variables from a .env file

app = FastAPI(title="AI Chat Demo")

client = OpenAI(
    api_key=os.getenv("DASHSCOPE_API_KEY"),
    base_url=os.getenv("BASE_URL")
)  # Initialize the OpenAI client with the API key
model_name = os.getenv("MODEL_NAME")  # Get the model name from environment variables

def chat_stream(message: str, history: list):
    messages = []
    for user_text,assistant_text,*_ in history:
        messages.append({"role": "user", "content": user_text})
        messages.append({"role": "assistant", "content": assistant_text})
    messages.append({"role": "user", "content": message})

    stream = client.chat.completions.create(
        model=model_name,
        messages=messages,
        stream=True,
        max_tokens=1024,
        temperature=0.7,
    )

    partial_text = ""
    for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            partial_text += chunk.choices[0].delta.content
            yield partial_text

demo = gr.ChatInterface(
    fn=chat_stream,
    title="AI Chat Demo",
    description="A simple chat interface for interacting with the AI model."
)

app = gr.mount_gradio_app(app, demo, path="/chat")  # Mount the Gradio app to the FastAPI app

#第一个初始demo
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)  # Run the FastAPI app with Uvicorn