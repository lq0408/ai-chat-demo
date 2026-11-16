import os
import sys

def main() -> None:
    """启动 AI Chat Demo 服务。"""
    import uvicorn
    from ai_chat_demo.app import create_app

    host = os.getenv("APP_HOST", "0.0.0.0")   # 容器需要 0.0.0.0 对外可达
    port = int(os.getenv("APP_PORT", "8000"))
    uvicorn.run(create_app(), host=host, port=port, access_log=False)