# AI Chat Demo
FastAPI + Gradio + Qwen 实现的 AI 应用入门项目，覆盖结构化输出与工具调用。

## 功能
| 模块 | 说明 | 技术点 |
|---|---|---|
| 普通对话 | 浏览器实时流式输出 | Streaming |
| 结构化输出 | 自然语言 → 符合 Schema 的 JSON | Pydantic |
| 业务助手 | 查订单、查库存、创建订单 | Tool Calling + SQLite |
| 知识库问答 | 上传文档 → 检索 → Qwen 回答 + 引用来源 | RAG（手写基础版） |

## 技术栈
- Python 3.14 / [uv](https://docs.astral.sh/uv/) 包管理
- FastAPI 0.142 + Uvicorn
- Gradio 6.29（Web UI）
- OpenAI SDK 0.x（对接 OpenRouter 兼容接口）
- SQLite（Python 标准库）
- PostgreSQL + pgvector（第 8 周：知识库持久化与向量检索）
- psycopg2-binary（Python PostgreSQL 驱动）
- Vue 3 + Vite + Element Plus（第 7–8 周：前端界面）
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
│   ├── tools.py             # Tool Schema 定义与执行分发
│   └── rag/                 # 第 5–6 周：手写基础 RAG
│       ├── __init__.py      # 包入口，导出所有公共类
│       ├── parser.py        # 文档解析（TXT/Markdown）
│       ├── chunker.py       # 文本切片（带 overlap 重叠）
│       ├── embedding.py     # 向量化（EmbeddingModel 接口 + 本地兜底）
│       ├── vector_store.py  # SQLite 向量库 + Top-K 检索
│       └── pipeline.py      # RAG 管道编排（ingest/search/answer）
│   ├── pg_db.py              # 第 8 周：PostgreSQL 连接池
│   ├── pg_models.py          # 第 8 周：Pydantic v2 分层 Schema
│   ├── pg_service.py         # 第 8 周：业务服务层（会话/文档/RAG/订单）
│   └── pg_routes.py          # 第 8 周：FastAPI 路由层（/api/v1）
├── docs/
│   └── schema.sql            # 第 8 周：PostgreSQL + pgvector 建表脚本
├── frontend/
│   ├── package.json          # 第 7–8 周：Vue 3 前端依赖
│   ├── vite.config.js        # 第 7–8 周：Vite 配置 + /api 代理
│   ├── index.html
│   └── src/
│       ├── main.js
│       ├── App.vue
│       ├── router/index.js
│       ├── api/api-v1.js     # 第 8 周：/api/v1 前端请求封装
│       └── views/
│           ├── PgChatView.vue    # 第 8 周：基于 pgvector 的 RAG 聊天界面
│           ├── PgKnowledgeView.vue # 第 8 周：文档上传与管理界面
│           ├── ChatView.vue      # 第 7 周：原有聊天界面
│           ├── KnowledgeView.vue # 第 7 周：原有知识库界面
│           ├── ExtractView.vue   # 第 3 周：结构化输出界面
│           ├── BusinessView.vue  # 第 4 周：业务助手界面
│           └── StreamView.vue    # 第 2 周：流式对话界面
├── tests/
│   ├── test_tools.py        # 第 4 周：工具调用测试
│   ├── test_rag.py          # 第 5 周：RAG 单元测试（12 个用例）
│   ├── test_rag_qa.py       # 第 6 周：RAG 问答测试
│   └── test_pg_api.py       # 第 8 周：PostgreSQL 路由接口测试
├── data/
│   └── knowledge/           # 第 6 周：知识库测试文档
│       ├── employee_handbook.txt
│       ├── leave_policy.txt
│       ├── reimbursement.txt
│       ├── it_support.txt
│       └── expense_guide.txt
└── *.db                     # SQLite 数据库文件（已 gitignore）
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
- [x] RAG 知识库（文档解析 → 切片 → 向量检索）
- [x] Vue 3 前端替换 Gradio
- [x] PostgreSQL + pgvector 持久化
- [x] Docker 部署（第 9 周）
- [x] 公网部署 + 可观测性（第 10 周）

## 第 5–6 周：手写基础 RAG 与企业知识库

### 功能说明

`src/ai_chat_demo/rag/` 实现了手写基础 RAG 管道，文档 → 解析 → 切片 → Embedding → 向量存储 → Top-K 检索 → Qwen 回答 + 引用来源。

| 模块 | 文件 | 职责 |
|------|------|------|
| 文档解析 | `rag/parser.py` | 读取 `.txt` / `.md`，返回纯文本 |
| 文本切片 | `rag/chunker.py` | 滑动窗口 + 句边界对齐 + overlap 重叠 |
| 向量化 | `rag/embedding.py` | Embedding 接口 + 本地兜底向量 + 余弦相似度 |
| 向量库 | `rag/vector_store.py` | SQLite 存储片段 + 向量，支持 Top-K 检索 |
| 管道编排 | `rag/pipeline.py` | `ingest()` / `search()` / `answer()` |

### 快速启动

```bash
# 1. 安装依赖
uv sync

# 2. 配置 API Key（用于 Qwen 生成答案）
cp .env.example .env
# 编辑 .env，填入 API_KEY / BASE_URL / MODEL_NAME

# 3. 启动服务
uv run python main.py

# 4. 访问知识库问答
# 浏览器打开 http://127.0.0.1:8000，切到「知识库问答」标签页
# 上传 data/knowledge/ 下的 .txt 文档，点击「导入选中文档」
# 提出问题，查看 AI 回答与引用来源
```

### 测试文档

`data/knowledge/` 已内置 5 个示例知识库文档：
- `employee_handbook.txt`：员工手册（入职、考勤、薪酬、离职）
- `leave_policy.txt`：休假政策（年假、病假、事假、婚假产假）
- `reimbursement.txt`：报销流程（时限、流程、发票要求）
- `it_support.txt`：IT 支持（密码重置、VPN、报修、软件安装）
- `expense_guide.txt`：差旅费报销标准

### 运行测试

```bash
# 第 5 周 RAG 测试
uv run python -m unittest tests.test_rag -v

# 第 4 周 工具调用测试（回归）
uv run python -m unittest tests.test_tools -v
```

### 成本说明

第 5–6 周 Embedding 默认使用 `LocalFallbackEmbedding`（本地哈希向量，¥0，无网络依赖）；Qwen 仅用于生成最终答案，走 OpenAI 兼容接口，按实际调用计费.


## 第 8 周：PostgreSQL + pgvector + 产品化

### 本周目标
把手写 RAG 从 SQLite 纯 Python 余弦检索迁移到 PostgreSQL + pgvector，实现数据持久化（重启后不丢）、用户/会话/文档/消息管理，并提供前后端分离的 `/api/v1` 接口，供 Vue 3 前端调用。

### 新增核心文件

| 文件 | 职责 |
|------|------|
| `docs/schema.sql` | PostgreSQL + pgvector 建表脚本（users / sessions / documents / document_chunks / messages / products / orders） |
| `src/ai_chat_demo/pg_db.py` | PostgreSQL 连接池（`ThreadedConnectionPool`，`get_connection()` 上下文管理器） |
| `src/ai_chat_demo/pg_models.py` | Pydantic v2 分层 Schema（会话、消息、文档、RAG 问答、订单） |
| `src/ai_chat_demo/pg_service.py` | 业务服务层：会话 CRUD、文档导入、pgvector Top-K 检索、RAG 问答、订单/库存 |
| `src/ai_chat_demo/pg_routes.py` | FastAPI 路由层，前缀 `/api/v1`，鉴权与权限校验 |
| `tests/test_pg_api.py` | 路由接口单元测试（会话创建、会话列表、RAG 持久化、跨用户权限拒绝） |

### 前端（Vue 3）

| 文件 | 职责 |
|------|------|
| `frontend/src/api/api-v1.js` | `/api/v1` 接口请求封装（会话、消息、文档、RAG 问答） |
| `frontend/src/views/PgChatView.vue` | 基于 pgvector 的 RAG 聊天界面（会话列表、历史消息、引用来源展示） |
| `frontend/src/views/PgKnowledgeView.vue` | 文档上传与管理界面（支持 .txt / .md / .markdown / .csv） |

### 快速启动（第 8 周）

```bash
# 1. 启动 PostgreSQL + pgvector（Docker）
docker run --name ai-pgvector -e POSTGRES_PASSWORD=123456 -p 5432:5432 -d pgvector/pgvector:pg16

# 2. 创建数据库并建表
docker exec -it ai-pgvector psql -U postgres -c "CREATE DATABASE ai_chat_demo;"
docker cp docs/schema.sql ai-pgvector:/tmp/schema.sql
docker exec -it ai-pgvector psql -U postgres -d ai_chat_demo -f /tmp/schema.sql

# 3. 配置环境变量
cp .env.example .env
# 编辑 .env，填入 PG_HOST / PG_PORT / PG_DB / PG_USER / PG_PASSWORD

# 4. 安装依赖并启动后端
uv sync
uv run python main.py

# 5. 启动前端（另一个终端）
cd frontend
npm install
npm run dev
# 浏览器打开 http://localhost:5173
```

### API 分层说明

- **路由层**（`pg_routes.py`）：只负责 HTTP 入参校验、鉴权、调用服务层，不写 SQL。
- **服务层**（`pg_service.py`）：负责事务、pgvector 检索、业务逻辑，路由层不直接碰 `psycopg2`。
- **连接层**（`pg_db.py`）：`ThreadedConnectionPool` 供 FastAPI 并发复用连接，`with get_connection()` 自动 commit/rollback/归还。

### 验收标准（第 8 周）

- [ ] PostgreSQL 正常启动，`docs/schema.sql` 执行无误，`vector` 扩展可用
- [ ] `.env` 中 PostgreSQL 配置正确，后端启动不报错
- [ ] 上传 txt/md 文档，能进入 PostgreSQL 并生成向量片段
- [ ] 提出问题，能基于 pgvector 检索回答并显示引用来源
- [ ] 重启后端后，同一会话的历史消息不丢
- [ ] 前端 Vue 3 能正常调用 `/api/v1/*` 接口
- [ ] `uv run python -m unittest tests.test_pg_api -v` 通过
- [x] Git 提交并打 Tag `v0.8-week08`

## 第 9 周：Docker 部署

### 本周目标
把第 8 周的后端 + PostgreSQL + pgvector + Vue 3 前端全栈打包成可一键启动的 Docker 服务，实现"别人电脑也能跑"。

### 新增核心文件

| 文件 | 职责 |
|------|------|
| `Dockerfile` | 后端镜像（python:3.14-slim + uv，`uv sync --no-install-project` 分层缓存，容器启动时自动建表） |
| `scripts/entrypoint.sh` | 后端入口：`pg_isready` 等待 db 就绪 → `psql` 执行 `docs/schema.sql` → 启动 CLI |
| `cli.py` | 容器入口（改绑 `0.0.0.0`，可用 `APP_HOST` / `APP_PORT` 覆盖；本地开发用 `main.py` 保持 `127.0.0.1`） |
| `frontend/Dockerfile` | 前端镜像（Node 20 构建 Vite 产物 → nginx 静态服务，多阶段构建） |
| `frontend/nginx.conf` | nginx：静态资源 + Vue Router fallback + `/api` 反代 → `backend:8000`，关闭缓冲支持 SSE/流式 |
| `docker-compose.yml` | 编排 db + backend + frontend，`db` 带 healthcheck，`backend` 等待 `service_healthy` 后启动，持久化卷 `ai_chat_pg_data` |
| `.dockerignore` | 构建上下文忽略 `.venv`、`.env`、`node_modules`、`dist` 等，避免密钥入镜像 |

### 启动入口说明

`main.py` 保留给本地开发（`uvicorn.run(..., host="127.0.0.1")`）；容器走 `cli.py`，`pyproject.toml` 注册了 `ai-chat-demo = "ai_chat_demo.cli:main"` 命令。这样本地不暴露局域网端口，容器又能被 nginx / 宿主访问。

### 快速启动（第 9 周）

```bash
# 1. 配置环境变量（关键：PG_HOST 本地为 localhost，compose 内被覆盖为 db）
cp .env.example .env
# 编辑 .env，填入 API_KEY / BASE_URL / MODEL_NAME（必填）

# 2. 一条命令构建并启动全部服务
docker compose up -d --build

# 3. 验证
docker compose ps                 # db 为 healthy、backend / frontend 为 Up
curl http://localhost:8000/health # {"status":"ok", ...}
curl http://localhost:5173/api/v1/sessions
# 浏览器打开 http://localhost:5173
```

停止：`docker compose down`（保留数据卷）；想清空数据：`docker compose down -v`

### 验收标准（第 9 周）

- [x] FastAPI Docker 化（`Dockerfile` 能构建并启动）
- [x] 前端 Docker 化（多阶段构建 + nginx，`5173` 能访问）
- [x] PostgreSQL 正常运行（`pgvector/pgvector:pg16`，`healthcheck` 通过，`docs/schema.sql` 自动执行）
- [x] 环境变量独立（`.env` 注入 compose，`.env` 在 `.gitignore` 且无密钥硬编码）
- [x] 新环境按 README 启动（`docker compose up -d --build` 一步到位）
- [x] 有基本日志（`docker compose logs -f backend` 能看到请求日志）
- [x] 重启后数据不丢（`docker compose restart backend` 后 session 历史仍可读取）

### 架构说明

```
localhost:5173  frontend(nginx) ── /api ──>  backend:8000 (FastAPI)
                                                 │  PG_HOST=db
                                                 ▼
                                            db:5432 (PostgreSQL + pgvector)
                                             卷：ai_chat_pg_data
```

### 常见问题

**Q: 前端页面能开，但接口全部 Bad Gateway？**
后端监听了 `127.0.0.1:8000`（容器回环），其他容器 / 宿主机连不了。容器启动入口（`cli.py`）必须 `uvicorn.run(..., host="0.0.0.0")`。

**Q: `docker compose` 会不会误用 FastGPT 的那份配置？**
不会。不带 `-f` 时只按固定名字找 `docker-compose.yml`；`docker-compose.fastgpt.yml` 必须显式 `-f docker-compose.fastgpt.yml` 才生效。两份不要同时跑，注意 5432 等端口冲突；诊断用 `docker compose config` 查看解析结果。

**Q: 构建报 `unable to upgrade to h2c, received 502`？**
Docker Desktop ↔ BuildKit 的瞬时通信故障，与 Dockerfile 内容无关（报错发生在解析前）。重跑 `docker build`，或完全退出重启 Docker Desktop（必要时 `wsl --shutdown`）后再试；检查 Docker Desktop → Settings → Resources → Proxies，若手动代理指向已停止的 Clash（127.0.0.1:7890）会被 502 拒绝。

## 第 10 周：公网部署与可观测性

### 本周目标

把第 9 周的「本机能跑的 Docker 栈」变成「外部设备能访问、出问题能查、数据丢不了」的可交付项目（里程碑 M10：第一个公网 AI 项目）。

### 新增核心文件

```
src/ai_chat_demo/logging_config.py   统一日志配置（stdout + LOG_LEVEL）
scripts/backup.ps1                   PostgreSQL + /app/data 备份（保留 14 份）
scripts/restore.ps1                  从备份恢复（DROP + 重建 + 回填）
```

改动文件：

- `src/ai_chat_demo/app.py`：`setup_logging()`、请求日志中间件、`BUSINESS_SYSTEM_PROMPT` 提到模块级
- `src/ai_chat_demo/cli.py`：`uvicorn.run(..., access_log=False)`
- `src/ai_chat_demo/llm_client.py`：重试 / 工具调用日志
- `main.py`：`access_log=False` 与容器入口保持一致
- `docker-compose.yml`：新增 `LOG_LEVEL` 与 `ai_chat_data:/app/data` 数据卷

### 日志：统一出口 + 三层粒度

所有日志走 `logging_config.setup_logging()`，格式统一、输出到 stdout（12-factor：日志是事件流，文件由平台收集，不写 `/app/logs`）。

```
2026-11-16 14:06:31 INFO    [ai_chat_demo.app]        POST /api/business -> 200 (14501.7ms)
2026-11-16 14:06:19 INFO    [ai_chat_demo.llm_client] 执行工具 check_inventory 参数={"product_name":"显示器"}
2026-11-16 14:08:06 WARNING [ai_chat_demo.llm_client] 上游 5xx 错误（status=502），第 1 次重试
```

| 层级 | 内容 | 为什么需要 |
|---|---|---|
| 请求层 | 方法 / 路径 / 状态码 / 耗时 | 回答「哪个接口慢」 |
| 工具层 | 工具名 + 参数前 200 字符 | 回答「模型调了什么、查了谁」 |
| 重试层 | 重试次数 + 状态码 | 回答「昨天下午为什么慢」——重试成功后用户无感，不记就彻底丢失 |

三条设计纪律：

1. **启动时 `root.handlers.clear()`**，否则 uvicorn 与 `basicConfig` 叠加会让一条日志打三遍。
2. **`access_log=False`**，请求日志只保留中间件这一个来源，避免重复计数与重复告警。
3. **自己的代码 INFO，别人的库 WARNING**（`httpx2`/`httpx` 已降到 WARNING），否则一次 LLM 调用一行噪音会冲走业务日志。

排查时用环境变量开详细日志，不必改代码重建：

```powershell
$env:LOG_LEVEL="DEBUG"; docker compose up -d --force-recreate backend
```

### 工具调用必须配 system prompt

`tools=TOOL_SCHEMAS` 只让模型「能」调用工具，让它「真的去调」还需要 system prompt 约束。实测同一个问题：

| 配置 | 现象 |
|---|---|
| 只传 `tools`，无 system prompt | 模型直接凭常识作答，`finish_reason=stop`、`tool_calls=0` |
| 加 `BUSINESS_SYSTEM_PROMPT` 要求「先调工具取真实数据」 | `finish_reason=tool_calls`，日志出现 `执行工具 check_inventory`，耗时从 4.8s 涨到 14.5s（多一次模型往返） |

判断工具链是否真的跑通，看**耗时翻倍 + 出现「执行工具」日志**，比看回答文本可靠得多。注意大量免费模型不支持 function calling，传了 `tools` 也不报错、只是当没看见；用 `tool_choice="required"` 可验证模型能力。

### 数据持久化

`database.py` 的 SQLite 与 `rag/vector_store.py` 的向量库都落在 `/app/data`。第 9 周没有挂卷，**容器重建数据全丢**。实测复现：下单 3 台显示器 → `docker compose up -d --force-recreate backend` → 订单凭空消失。

修法是给 backend 挂命名卷：

```yaml
    volumes:
      - ai_chat_data:/app/data
```

验证方式：下单 → 强制重建容器 → 再查订单，数据仍在。

### 备份与恢复

```powershell
# 备份（产出 backups/postgres_<时间戳>.sql + data_<时间戳>.tar.gz，自动保留最近 14 份）
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\backup.ps1

# 恢复（会 DROP 并重建数据库，当前数据被覆盖）
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\restore.ps1 -Latest
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\restore.ps1 -Timestamp 20261116_221502
```

恢复演练结论：备份含 7 张表（`document_chunks` / `documents` / `messages` / `orders` / `products` / `sessions` / `users`），恢复后会话、消息、文档、片段、订单全部回填，**备份之后新增的金丝雀订单被正确回滚**。

两个踩过的坑，都写进脚本注释了：

1. **`pg_dump` 必须带 `--if-exists`**。`--clean` 会生成 `DROP TABLE public.sessions;`，导入全新空库时这句报 `relation "public.sessions" does not exist`，配合 `psql -v ON_ERROR_STOP=1` 会让整个恢复在第 21 行中止——**一行数据都进不去，但脚本看起来「跑完了」**。这是最阴险的一类故障：退出码和日志都在骗你。
2. **PowerShell 脚本必须存成 UTF-8 BOM**。否则中文注释被按 GBK 解析，出现 `Array index expression is missing`；更隐蔽的表现是变量名被乱码吞掉，`pg_dump` 报 `option requires an argument -- 'f'`。

### 公网访问

用 Cloudflare 无账号临时隧道（¥0，无需备案与服务器）：

```powershell
winget install Cloudflare.cloudflared --source winget
cloudflared tunnel --url http://localhost:5173 --no-autoupdate
```

输出形如 `https://xxx-yyy-zzz.trycloudflare.com`，隧道指向 **frontend 的 5173**（由 nginx 反代 `/api`），不是后端的 8000——这样前端和接口同源，省掉 CORS。

实测验收：

| 项目 | 结果 |
|---|---|
| 公网首页 | `200`，TTFB 1.2s |
| 公网调列表接口 | `200`，返回真实会话 |
| 公网调 AI 业务接口 | `200`，返回「显示器的实时库存是 17 台」（真实走工具查库） |
| API Key 泄漏 | `.env` 被 `.gitignore` 忽略；仓库仅 `fastgpt_client.py` 注释里有 `sk-or-v1-...` 占位符 |

**临时隧道没有可用性保证，URL 每次重启都变**，只适合演示与验收。要长期可用需换成命名隧道（需要域名）或云服务器 + Caddy（见 `docs/deploy.md`）。

### 已知问题（第 11 周处理）

- `llm_client.py` 里 `chat_stream` / `achat_stream` / `chat_with_tools` 各自实现了一遍重试逻辑，改重试策略要改三处，且三处的重试条件已不完全一致。
- LLM 故障时接口仍返回 **HTTP 200**（异常被 `catch` 成中文文本塞进正常响应），云监控看到一片绿。应改为抛自定义异常 → 路由层 `raise HTTPException(status_code=502)`。
- `tests/test_rag_qa.py` 的 5 个用例依赖 `sentence_transformers`，它未写入 `pyproject.toml` 且容器 `uv sync --frozen` 不会安装，属既有问题（生产走 `LocalFallbackEmbedding`，不影响运行）。

### 验收标准（第 10 周）

- [x] 有公网 URL，外部设备能访问（`trycloudflare.com` 临时隧道）
- [x] AI 正常调用（公网调 `/api/business` 走通 Tool Calling 并返回实时库存）
- [x] 日志正常（请求 / 工具 / 重试三层，统一格式 + 耗时）
- [x] API Key 未泄露（`.env` 已忽略，仓库无真实密钥）
- [x] 重启后可恢复（`/app/data` 挂卷，容器重建数据不丢）
- [x] 有备份恢复能力（`backup.ps1` / `restore.ps1`，金丝雀回滚验证通过）
- [x] Git 提交并打 Tag `v0.10-week10`

## License

MIT