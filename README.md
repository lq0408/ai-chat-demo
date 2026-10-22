# AI Chat Demo
FastAPI + Gradio + Qwen 实现的 AI 应用入门项目，覆盖结构化输出与工具调用。

## 功能
| 模块 | 说明 | 技术点 |
|---|---|---|
| 普通对话 | 浏览器实时流式输出 | Streaming |
| 结构化输出 | 自然语言 → 符合 Schema 的 JSON | Pydantic |
| 业务助手 | 查订单、查库存、创建订单 | Tool Calling + SQLite |

## 技术栈
- Python 3.14 / [uv](https://docs.astral.sh/uv/) 包管理
- FastAPI 0.142 + Uvicorn
- Gradio 6.29（Web UI）
- OpenAI SDK 0.x（对接 OpenRouter 兼容接口）
- SQLite（Python 标准库）
- Pydantic v2

## 快速开始

### 4.1 环境要求

- Python 3.14+
- [uv](https://docs.astral.sh/uv/getting-started/installation/)

### 4.2 安装依赖

\`\`\`bash
uv sync
\`\`\`

### 4.3 配置 API Key

复制环境变量模板：

\`\`\`bash
cp .env.example .env
\`\`\`

编辑 \`.env\`：

\`\`\`
API_KEY=你的 API Key
BASE_URL=https://openrouter.ai/api/v1
MODEL_NAME=你的模型名
\`\`\`

> \`.env\` 已被 \`.gitignore\` 忽略，不会提交到仓库。

### 4.4 启动

\`\`\`bash
uv run python main.py
\`\`\`

或使用命令行入口：

\`\`\`bash
uv run ai-chat-demo
\`\`\`

### 4.5 访问

浏览器打开 <http://127.0.0.1:8000>

## 目录结构

\`\`\`
ai-chat-demo/
├── main.py                  # 开发入口（薄壳，转调 create_app）
├── .env.example             # 环境变量模板
├── src/ai_chat_demo/
│   ├── app.py               # FastAPI + Gradio 装配，create_app() 工厂
│   ├── cli.py               # 命令行入口
│   ├── llm_client.py        # LLM 客户端：流式 / 非流式 / 工具调用 / 重试
│   ├── database.py          # SQLite 数据访问与建表
│   └── tools.py             # Tool Schema 定义与执行分发
├── tests/
│   └── test_tools.py        # 工具调用测试
└── data/                    # SQLite 数据库文件（已 gitignore）
\`\`\`

## 核心设计

### 6.1 工具调用的两套定义

\`tools.py\` 里刻意分了两个东西：

- \`TOOL_SCHEMAS\` —— 给**模型**看的 JSON Schema，决定模型"什么时候该调工具"
- \`TOOL_FUNCTIONS\` —— 给 **Python** 看的函数映射，负责真正执行

两者函数名必须一一对应，测试 \`test_01_schema_matches_functions\` 守住这条约束。

### 6.2 重试与错误处理

\`llm_client._create_with_retry()\` 统一处理所有重试：

- 连接失败 / 限流 → 指数退避重试
- 5xx → provider 瞬时故障，重试
- **HTTP 200 但 body 里没有 \`choices\`** → OpenRouter 上游 provider 在产出 token 前失败，
  OpenAI SDK 不会抛异常，必须自己判断

业务方法（\`chat_normal\` / \`chat_with_tools\`）只负责把异常翻译成人话，不重复重试。

### 6.3 Gradio 6 的 history 格式

Gradio 6 的聊天历史是 \`[{'role': ..., 'content': ...}]\`（**dict 列表**），
不是早期版本的 \`[(user, assistant)]\` 元组列表。

\`app.py\` 的 \`history_to_messages()\` 负责转换，并把多模态的 \`content\`
（可能是 \`[{'path': ...}, '文本']\` 混合列表）规整成纯文本——
模型 API 要求 content 列表的元素必须全是 dict，否则报 400。

## 测试

\`\`\`bash
uv run python -m unittest tests.test_tools -v
\`\`\`

覆盖：工具名一致性、库存/订单查询、下单扣减、库存不足回滚、异常入参。

## 常见问题

**Q: 提示「服务错误 502」？**
上游 provider 临时不可用。程序自动重试 2 次（指数退避 2s / 4s），仍失败则稍后再试。

**Q: 提示「模型服务返回空响应」？**
同上，是 OpenRouter 返回了 HTTP 200 但没有 choices 的情况。

**Q: 提示 400 \`"messages[1].content[0]" must be an object\`？**
历史消息格式不符合 API 要求，\`history_to_messages()\` 会统一规整。
若仍遇到，说明 content 出现了新的形态，需要补充规整规则。

**Q: 首次启动报「no such table: products」？**
数据库未初始化。正常启动会自动建表；若手动删过 \`data/\` 目录，重启即可。

**Q: Windows 终端输出中文乱码 / \`UnicodeEncodeError\`？**
终端编码是 GBK。运行 \`chcp 65001\` 切换 UTF-8，或用 \`PYTHONIOENCODING=utf-8\`。
（Web 界面不受影响，浏览器是 UTF-8。）

**Q: 支持流式 + 工具调用吗？**
当前工具调用走非流式。流式下 \`tool_calls\` 是增量分片（id 在首个 chunk、
arguments 分散在后续 chunk），需要额外累积拼接，是下一步的优化项。

## 后续计划

- [ ] 流式输出 + 工具调用（增量 \`tool_calls\` 拼接）
- [ ] RAG 知识库（文档解析 → 切片 → 向量检索）
- [ ] Vue 3 前端替换 Gradio
- [ ] PostgreSQL + pgvector 持久化
- [ ] Docker 部署

## License

MIT