import logging
import os
import time
import json
import asyncio
from openai import APIStatusError, AsyncOpenAI, OpenAI
from openai import APIError, APIConnectionError, AuthenticationError, RateLimitError
from dotenv import load_dotenv
from ai_chat_demo.tools import execute_tool_function, TOOL_SCHEMAS

load_dotenv(encoding="utf-8")

logger = logging.getLogger(__name__)

class Llmclient:
    def __init__(self):
        self.api_key = os.getenv("API_KEY")
        self.base_url = os.getenv("BASE_URL")
        self.model = os.getenv("MODEL_NAME")
        #请求配置
        # 模型首 token 和长文本生成可能超过 10 秒；允许通过环境变量调整。
        self.timeout = float(os.getenv("LLM_TIMEOUT_SECONDS", "120"))
        self.max_retry = int(os.getenv("LLM_MAX_RETRY", "2"))
        # max_tokens 是输出上限，不是输入长度；避免误设为 256k 导致请求异常/过量生成。
        self.max_length = int(os.getenv("LLM_MAX_TOKENS", "4096"))
        self.max_tools_execute = 5 #工具最大循环次数
        self.temparature = 0.7  # 温度参数，控制生成文本的随机性
        # 同步客户端继续供普通问答、工具调用和 Gradio 使用。
        self.client = OpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=self.timeout,
        )
        # 异步客户端专门用于 FastAPI 的异步流式接口。
        self.async_client = AsyncOpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=self.timeout,
        )

    async def aclose(self):
        """关闭异步 HTTP 客户端，释放连接池资源。"""
        await self.async_client.close()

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

    async def achat_stream(self, messages: list):
        """异步流式调用模型。

        这是一个异步生成器：底层使用 AsyncOpenAI 异步请求，
        每收到一个文本片段就 yield 给 FastAPI，不必等待完整回答。
        """
        attempt = 0

        while attempt <= self.max_retry:
            stream = None
            produced = False

            try:
                # create 本身需要 await；stream=True 返回异步流对象。
                stream = await self.async_client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    stream=True,
                    temperature=self.temparature,
                    max_tokens=self.max_length,
                )

                # AsyncOpenAI 的流必须用 async for 遍历。
                async for chunk in stream:
                    if chunk.choices and chunk.choices[0].delta.content:
                        produced = True
                        yield chunk.choices[0].delta.content

                if not produced:
                    yield "模型未返回内容，请重试或调整 max_tokens"
                return

            except AuthenticationError as e:
                yield f"认证错误: {str(e)}"
                return

            except (APIConnectionError, RateLimitError) as e:
                attempt += 1
                # 已经输出过内容就不能从头重试，否则前端会收到重复文本。
                if produced or attempt > self.max_retry:
                    yield f"网络/限流异常: {str(e)}"
                    return
                await asyncio.sleep(1)

            except APIStatusError as e:
                if e.status_code is not None and e.status_code >= 500 and not produced:
                    attempt += 1
                    if attempt <= self.max_retry:
                        await asyncio.sleep(2 ** attempt)
                        continue
                yield f"服务错误: {e.status_code} {str(e)}"
                return

            except APIError as e:
                yield f"API错误: {str(e)}"
                return

            except Exception as e:
                yield f"未知错误: {str(e)}"
                return

            finally:
                # 正常结束、异常或客户端取消生成时，都尽量释放 HTTP 流连接。
                if stream is not None:
                    try:
                        await stream.close()
                    except Exception:
                        pass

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
                    args_preview = (tool_call.function.arguments or "")[:200]
                    logger.info("执行工具 %s 参数=%s", tool_call.function.name, args_preview)
                    result = execute_tool_function(tool_call.function.name, tool_call.function.arguments)
                    messages.append(
                        {
                            "role":"tool",
                            "tool_call_id": tool_call.id,
                            "content": json.dumps(result, ensure_ascii=False),
                        }
                    )
            logger.warning("工具调用超过 %d 次上限，终止循环", self.max_tools_execute)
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
                    logger.warning(
                        "上游返回空 choices（provider 未产出 token），第 %d 次重试", attempt
                    )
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
                    logger.warning(
                        "上游 5xx 错误（status=%s），第 %d 次重试", e.status_code, attempt
                    )
                    if attempt > self.max_retry:
                        raise
                    time.sleep(2 ** attempt)
                    continue
                raise
