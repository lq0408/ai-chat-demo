
from ai_chat_demo.app import create_app

#第一个初始demo
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(create_app(), host="127.0.0.1", port=8000, access_log=False)  # Run the FastAPI app with Uvicorn