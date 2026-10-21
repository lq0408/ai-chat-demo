import sys

def main() -> None:
    """启动 AI Chat Demo 服务。"""
    import uvicorn
    from ai_chat_demo.app import create_app

    uvicorn.run(create_app(), host="127.0.0.1", port=8000)