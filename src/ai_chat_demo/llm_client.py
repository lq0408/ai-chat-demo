import os
import time
from openai import OpenAI
from openai import APIError, APIConnectionError, AuthenticationError, RateLimitError
from dotenv import load_dotenv


load_dotenv(encoding="utf-8")

class Llmclient:
    def __init__(self):
        self.api_key = os.getenv("DASHSCOPE_API_KEY")
        self.base_url = os.getenv("BASE_URL")
        self.model = os.getenv("MODEL_NAME")
        #请求配置
        self.timeout = 10  # 请求超时时间，单位为秒
        self.max_retry = 2  # 最大重试次数
        self.max_length = 2048  # 最大输入长度
        self.temparature = 0.7  # 温度参数，控制生成文本的随机性
        self.client = OpenAI(
            api_key = self.api_key,
            base_url = self.base_url,
            timeout = self.timeout
        )

    def chat_normal(self, messages: list,response_format = None):
        kwargs = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "temperature": self.temparature,
            "max_tokens": self.max_length
        }
        if response_format is not None:
            kwargs["response_format"] = response_format
        """普通非流式调用"""
        attempt = 0
        while attempt <= self.max_retry:
            try:
                resp = self.client.chat.completions.create(**kwargs)
                return resp.choices[0].message.content
            except (APIConnectionError, RateLimitError) as e:
                attempt += 1
                if attempt > self.max_retry:
                    return f"网络/限流异常: {str(e)}"
                time.sleep(1)  # 等待一段时间后重试
            except AuthenticationError as e:
                return f"认证错误: {str(e)}"
            except APIError as e:
                return f"API错误: {str(e)}"
            except Exception as e:
                return f"未知错误: {str(e)}"

    def chat_stream(self, messages: list):
        """流式调用"""
        attempt = 0
        while attempt <= self.max_retry:
            try:
                stream = self.client.chat.completions.create(
                    model = self.model,
                    messages = messages,
                    stream = True,
                    temperature = self.temparature,
                    max_tokens = self.max_length
                )
             
                for chunk in stream:
                    if chunk.choices and chunk.choices[0].delta.content:
                        yield chunk.choices[0].delta.content
                return
            except (APIConnectionError, RateLimitError) as e:
                attempt += 1
                if attempt > self.max_retry:
                    yield f"网络/限流异常: {str(e)}"
                    return
                time.sleep(1)  # 等待一段时间后重试
            except AuthenticationError as e:
                yield f"认证错误: {str(e)}"
                return
            except APIError as e:
                yield f"API错误: {str(e)}"
                return
            except Exception as e:
                yield f"未知错误: {str(e)}"
                return

