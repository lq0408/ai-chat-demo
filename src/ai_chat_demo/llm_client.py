import os
import time
import json
from openai import APIStatusError, OpenAI
from openai import APIError, APIConnectionError, AuthenticationError, RateLimitError
from dotenv import load_dotenv
from ai_chat_demo.tools import execute_tool_function, TOOL_SCHEMAS

load_dotenv(encoding="utf-8")

class Llmclient:
    def __init__(self):
        self.api_key = os.getenv("API_KEY")
        self.base_url = os.getenv("BASE_URL")
        self.model = os.getenv("MODEL_NAME")
        #请求配置
        self.timeout = 10  # 请求超时时间，单位为秒
        self.max_retry = 2  # 最大重试次数
        self.max_length = 256000  # 最大输入长度
        self.max_tools_execute = 5 #工具最大循环次数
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
        try:
            resp = self._create_with_retry(**kwargs)
            content = resp.choices[0].message.content
            if content is None:
                finish = resp.choices[0].finish_reason
                return f"模型未返回内容（finish_reason={finish}），请重试或调整 max_tokens"
            return content
        except (APIConnectionError, RateLimitError) as e:
            return f"网络/限流异常: {str(e)}" 
        except AuthenticationError as e:
            return f"认证错误: {str(e)}"
        except APIError as e:
            return f"API错误: {str(e)}"
        except RuntimeError as e:
            return f"模型服务暂时不可用，请稍后重试: {str(e)}"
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
                produced = False
                for chunk in stream:
                    if chunk.choices and chunk.choices[0].delta.content:
                        produced = True
                        yield chunk.choices[0].delta.content
                if not produced:
                    yield "模型未返回内容，请重试或调整 max_tokens"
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
            except APIStatusError as e:
                if e.status_code is not None and e.status_code >= 500:
                    attempt += 1
                    if attempt > self.max_retry:
                        yield f"服务错误: {e.status_code}"
                        return
                    time.sleep(2 ** attempt)
                    continue
                yield f"服务错误: {e.status_code}"
                return
            except Exception as e:
                yield f"未知错误: {str(e)}"
                return

    def chat_with_tools(self, messages: list):
        """处理工具调用，并将工具执行结果交回模型。"""
        messages = list(messages)  # 创建消息的副本，以便在循环中修改

        try:
            for _ in range(self.max_tools_execute):
                response = self._create_with_retry(
                    model = self.model,
                    messages = messages,
                    stream = False,
                    tools = TOOL_SCHEMAS,
                    temperature = self.temparature,
                    max_tokens = self.max_length
                )

                choice = response.choices[0]
                message = choice.message

                if not message.tool_calls:
                    return message.content or ""  # 如果没有函数调用，直接返回内容

                messages.append(
                    {
                        "role": "assistant",
                        "content": message.content,
                        "tool_calls": [tc.model_dump()for tc in message.tool_calls],
                    }
                )

                for tool_call in message.tool_calls:
                    result = execute_tool_function(tool_call.function.name, tool_call.function.arguments)
                    messages.append(
                        {
                            "role":"tool",
                            "tool_call_id": tool_call.id,
                            "content": json.dumps(result, ensure_ascii=False),
                        }
                    )
            return "工具调用次数过多，请换个问法。"
        except (APIConnectionError, RateLimitError) as e:
            return f"网络/限流异常: {str(e)}"
        except AuthenticationError as e:
            return f"认证错误: {str(e)}"
        except APIStatusError as e:
            return f"服务错误: {e.status_code} {str(e)}"
        except APIError as e:
            return f"API错误: {str(e)}"
        except RuntimeError as e:
            return f"模型服务暂时不可用，请稍后重试: {str(e)}"
        except Exception as e:
            return f"未知错误: {str(e)}"

    def _create_with_retry(self, **kwargs):
        """带重试的 create 调用。

        OpenRouter 偶尔返回 HTTP 200 但 body 里没有 choices（上游 provider
        在产出 token 前失败），这种情况 openai 库不会抛异常，必须自己判断。
        """
        attempt = 0
        while attempt <= self.max_retry:
            try:
                response = self.client.chat.completions.create(**kwargs)
                if not response.choices:
                    attempt += 1
                    if attempt > self.max_retry:
                        raise RuntimeError("模型服务返回空响应（上游 provider 不可用）")
                    time.sleep(2 ** attempt)
                    continue
                return response
            except (APIConnectionError, RateLimitError):
                attempt += 1
                if attempt > self.max_retry:
                    raise
                time.sleep(2 ** attempt)
            except APIStatusError as e:
                # 5xx = provider 瞬时故障，值得重试
                if e.status_code is not None and e.status_code >= 500:
                    attempt += 1
                    if attempt > self.max_retry:
                        raise
                    time.sleep(2 ** attempt)
                    continue
                raise
