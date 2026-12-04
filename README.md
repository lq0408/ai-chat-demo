# AI Chat Demo

面向企业场景的全栈 AI 应用示例仓库，包含三个可独立演示的交付物：企业知识库问答、业务助手（Tool Calling）、AI 数据分析助手（另含流式对话与结构化信息抽取基础能力）。后端 FastAPI，前端 Vue 3，数据层 PostgreSQL + pgvector，支持 Docker Compose 一键启动与公网演示。

## 目录

- [功能总览](#功能总览)
- [系统架构](#系统架构)
- [快速开始](#快速开始)
- [作品一：企业知识库问答](#作品一企业知识库问答)
- [作品二：业务助手（Tool Calling）](#作品二业务助手tool-calling)
- [作品三：AI 数据分析助手](#作品三ai-数据分析助手)
- [接口参考](#接口参考)
- [数据模型](#数据模型)
- [可观测性](#可观测性)
- [备份与恢复](#备份与恢复)
- [部署](#部署)
- [测试](#测试)
- [项目结构](#项目结构)
- [已知限制](#已知限制)
- [许可证](#许可证)

## 功能总览

| 能力 | 说明 | 关键技术 |
|---|---|---|
| 流式对话 | 浏览器逐字输出，首字延迟低 | SSE + FastAPI StreamingResponse |
| 结构化抽取 | 自然语言转符合 Schema 的 JSON，含字段级校验 | Pydantic v2 + Function Calling |
| 业务助手 | 查订单、查库存、创建订单，由模型自主决定调用 | Tool Calling |
| 知识库问答 | 文档上传 → 解析切片 → 向量检索 → 生成回答 + 引用来源 | pgvector 余弦检索 |
| 数据分析 | 上传 CSV / Excel → 生成 pandas 代码沙箱执行 → 输出业务报告 | pandas + 受限 exec + 自愈重试 |
| 会话管理 | 多会话隔离、历史消息持久化、按用户隔离 | PostgreSQL |
| 容器化交付 | 三服务编排，数据库健康检查，数据卷持久化 | Docker Compose |
| 可观测性 | 请求耗时、工具调用、重试三层结构化日志 | logging + stdout |
| 备份恢复 | 全量备份与按时间点恢复 | pg_dump + tar |

## 系统架构

```mermaid
flowchart TB
    subgraph Client["客户端"]
        U["浏览器 / 移动设备"]
    end

    subgraph Edge["接入层"]
        T["Cloudflare Tunnel<br/>可选，公网演示用"]
        N["nginx :80<br/>静态资源 + /api 反向代理"]
    end

    subgraph App["应用层 FastAPI :8000"]
        R1["路由层<br/>pg_routes.py / app.py"]
        R2["服务层<br/>pg_service.py"]
        R3["LLM 客户端<br/>llm_client.py"]
        R4["RAG 管道<br/>rag/pipeline.py"]
        R5["工具执行<br/>tools.py"]
        R6["数据分析<br/>analysis/"]
    end

    subgraph Data["数据层"]
        P[("PostgreSQL 16<br/>+ pgvector<br/>卷 ai_chat_pg_data")]
        S[("本地文件<br/>/app/data<br/>卷 ai_chat_data")]
    end

    subgraph Ext["外部依赖"]
        L["OpenAI 兼容 LLM 接口<br/>OpenRouter / Qwen"]
        E["Embedding 接口"]
    end

    U -->|"HTTPS"| T
    T -->|"HTTP"| N
    N -->|"静态文件"| U
    N -->|"/api/*"| R1
    R1 --> R2
    R1 --> R6
    R2 --> P
    R2 --> R3
    R2 --> R4
    R4 --> P
    R3 --> R5
    R6 --> R3
    R5 --> P
    R3 -->|"Chat Completions"| L
    R4 -->|"向量化"| E
    R2 --> S
```

### 一次问答请求的完整链路

```mermaid
sequenceDiagram
    participant B as 浏览器
    participant N as nginx
    participant R as 路由层
    participant S as 服务层
    participant V as pgvector
    participant L as LLM

    B->>N: POST /api/v1/rag/ask
    N->>R: 反向代理（同源，无 CORS）
    R->>R: Pydantic 入参校验 + 用户鉴权
    R->>S: ask_rag(question, session_id, top_k)
    S->>V: 向量化问题 → 余弦 Top-K 检索
    V-->>S: 命中片段 + 文档元数据
    S->>L: Prompt = 片段 + 问题
    L-->>S: 生成结果
    S->>S: 写入 messages 表
    S-->>R: 回答 + 引用来源
    R-->>B: 200 JSON
```

### 工具调用的决策与执行

```mermaid
sequenceDiagram
    participant B as 浏览器
    participant R as 路由层
    participant L as LLM
    participant T as 工具执行器
    participant D as PostgreSQL

    B->>R: POST /api/business
    R->>L: messages + tools schema + system prompt
    L-->>R: tool_calls: check_inventory(product_name)
    R->>T: 按名称分发执行
    T->>D: SELECT stock FROM products
    D-->>T: 实时库存
    T-->>R: {success: true, data: ...}
    R->>L: 追加 role=tool 消息
    L-->>R: 自然语言结论
    R-->>B: 200 回答文本
```

工具清单与职责：

| 工具 | 入参 | 行为 | 失败语义 |
|---|---|---|---|
| `check_inventory` | `product_name` | 查询商品实时库存 | 商品不存在返回 `success=false` + 中文原因 |
| `get_order` | `order_id` | 按订单号查询详情 | 订单不存在返回 `success=false` |
| `create_order` | `product_name`, `quantity` | 校验库存 → 创建订单 → 扣减库存 | 库存不足时整单回滚，返回缺口数量 |

## 快速开始

### 环境要求

- Docker 与 Docker Compose v2（唯一必需依赖）
- 若不走容器：Python 3.14+ 与 [uv](https://docs.astral.sh/uv/)
- 一个 OpenAI 兼容的 LLM 接口凭据

### 配置

```bash
cp .env.example .env
```

编辑 `.env`，按需填写：

| 变量 | 必填 | 说明 |
|---|---|---|
| `API_KEY` | 是 | 对话与工具调用使用的密钥 |
| `BASE_URL` | 是 | OpenAI 兼容接口地址，如 `https://openrouter.ai/api/v1` |
| `MODEL_NAME` | 是 | 对话模型标识 |
| `EMBEDDING_API_KEY` / `EMBEDDING_BASE_URL` / `EMBEDDING_MODEL_NAME` | 否 | 向量化接口；未配置时回退到本地确定性向量 |
| `PG_HOST` / `PG_PORT` / `PG_DB` / `PG_USER` / `PG_PASSWORD` | 否 | PostgreSQL 连接参数，容器内由 compose 注入 |
| `LOG_LEVEL` | 否 | 日志级别，默认 `INFO` |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_RETRY` / `LLM_MAX_TOKENS` | 否 | 超时、重试次数、单次生成上限 |

`.env` 已被 `.gitignore` 排除。变量优先级为：Shell 环境变量 > `.env` > Compose 默认值，临时覆盖时用 `Remove-Item Env:API_KEY`（PowerShell）或 `unset API_KEY`（bash）清理，否则会静默覆盖 `.env`。

### 启动

```bash
docker compose up -d --build
```

### 验证

```bash
docker compose ps                            # db 为 healthy，backend / frontend 为 Up
curl http://localhost:8000/health            # {"status":"ok", ...}
curl http://localhost:5173/api/v1/sessions   # 会话列表
```

浏览器打开 <http://localhost:5173>。

### 停止

```bash
docker compose down      # 保留数据卷
docker compose down -v   # 同时删除数据卷（不可恢复）
```

### 本地开发（不走容器）

```bash
uv sync
uv run python main.py          # 后端 127.0.0.1:8000
cd frontend && npm install && npm run dev   # 前端 5173
```

## 作品一：企业知识库问答

### 解决的问题

企业制度文档散落在共享盘与个人电脑中，员工查询依赖口口相传，制度更新后旧版本仍在流传。本模块把文档变成可检索的知识库，回答附带引用来源，便于核对原文。

### 核心能力

- 上传 `.txt` / `.md` / `.markdown` / `.csv`，服务端解析、切片、向量化并入库
- 提问时检索最相关的片段，拼装 Prompt 交由 LLM 生成回答
- 回答携带引用来源（文档名 + 片段），可回溯原文
- 会话维度的多轮上下文，历史消息持久化

### 关键实现

| 环节 | 位置 | 说明 |
|---|---|---|
| 文档解析 | `src/ai_chat_demo/rag/parser.py` | 按扩展名读取为纯文本 |
| 切片 | `src/ai_chat_demo/rag/chunker.py` | 滑动窗口 + 句边界对齐 + overlap，避免语义在边界被切断 |
| 向量化 | `src/ai_chat_demo/rag/embedding.py` | 接口抽象 + 本地确定性兜底（无外部依赖，零成本） |
| 向量存储 | `docs/schema.sql` 的 `document_chunks` | `vector` 列 + 余弦距离索引 |
| 检索编排 | `src/ai_chat_demo/rag/pipeline.py` | `ingest()` / `search()` / `answer()` |
| 路由 | `pg_routes.py` 的 `/api/v1/documents/upload`、`/api/v1/rag/ask` | 上传、列表、问答 |

### 验收要点

- [x] 至少导入 5 个文档（`data/knowledge/` 内置员工手册、休假政策、报销流程、IT 支持、差旅标准）
- [x] 能基于知识库回答，并显示引用来源
- [x] 20 个测试问题可批量回归（`tests/test_questions.py`）
- [x] 文档与片段落库 PostgreSQL，重启不丢

### 测试数据

```bash
docker exec ai-chat-backend ls /app/data/knowledge
# employee_handbook.txt  leave_policy.txt  reimbursement.txt
# it_support.txt         expense_guide.txt
```

### 界面截图

![作品一：企业知识库问答](docs/screenshots/work1_rag.png)

## 作品二：业务助手（Tool Calling）

### 解决的问题

客服与销售在回答「某商品还有多少库存」「订单到哪一步了」时必须登录后台逐条查询，且下单操作分散在多个页面。本模块让自然语言直接驱动业务接口，由模型判断需要调用哪个工具、传什么参数。

### 核心能力

- 三个业务工具：库存查询、订单查询、创建订单
- 模型自主决策调用时机，无需前端硬编码流程
- 创建订单前先查库存，库存不足时明确告知缺口并整单回滚
- 每次工具调用记录名称与参数摘要，便于审计

### 关键实现

工具定义分成两份，职责分离：

| 定义 | 位置 | 消费者 | 作用 |
|---|---|---|---|
| `TOOL_SCHEMAS` | `src/ai_chat_demo/tools.py` | LLM | JSON Schema，决定模型「能调什么、何时调」 |
| `TOOL_FUNCTIONS` | `src/ai_chat_demo/tools.py` | Python | 名称到实现函数的映射，负责真实执行 |

两者函数名必须一一对应，由 `tests/test_tools.py` 中的一致性用例守护。

系统提示词位于 `src/ai_chat_demo/app.py` 的 `BUSINESS_SYSTEM_PROMPT`（模块级常量）。**这是工具链能否跑通的关键**：仅传 `tools` 参数只让模型「有能力」调用，是否真的调用取决于 system prompt 中的显式约束。缺少该约束时，模型会凭先验常识直接作答，日志中不出现工具调用记录，耗时也停留在单次模型往返的量级。

### 验收要点

- [x] 三个工具可被模型正确选中并传参
- [x] 工具返回值能被模型正确解释为用户可读结论
- [x] 库存不足时整单回滚，不产生半成品订单
- [x] 工具调用可观测（日志含工具名与参数前 200 字符）

### 界面截图

![作品二：业务助手](docs/screenshots/work2_business.png)

## 作品三：AI 数据分析助手

### 解决的问题

业务人员拿到销售或运营表格（CSV / Excel）后，往往需要写复杂透视表或脚本才能得出结论；而直接把整张表塞给大模型不仅 Token 成本高、受限于上下文长度，还会引发严重的“算术幻觉”。本模块先提取数据画像交由模型编写 pandas 代码，在受限沙箱中算出精确结果后再生成业务分析报告，确保每个数字有据可查。

### 核心能力

- 支持 `.csv` / `.tsv` / `.txt` / `.xlsx` / `.xls` 上传，自动识别 `utf-8-sig` / `utf-8` / `gbk` / `gb18030` 编码并清洗表头空格
- 自动生成数据画像（行数、列类型、数值范围/均值、低基数类别取值、缺失率、前 5 行样例）
- 受限 `exec` 沙箱执行（白名单 `__builtins__` + 高危关键字拦截 + 独立线程 10s 超时 + `df.copy()` 隔离）
- 代码报错自愈闭环：执行失败时自动把异常信息喂回模型修正并重试（最多 2 次）
- 结构化结果协议：统一序列化 `DataFrame` / `Series` / 标量，前端自适应表格渲染并支持折叠查看生成的 pandas 代码
- 另保留 `/api/extract` 结构化信息抽取能力（Pydantic v2 校验），作为基础能力支撑业务流程

### 关键实现

| 环节 | 位置 | 说明 |
|---|---|---|
| 数据加载与画像 | `src/ai_chat_demo/analysis/loader.py` | 多编码 CSV/Excel 读取与结构特征提取 |
| 沙箱执行与自愈 | `src/ai_chat_demo/analysis/executor.py` | 生成 pandas 代码、安全拦截、超时执行与报错重试 |
| 报告生成 | `src/ai_chat_demo/analysis/report.py` | 严格绑定真实计算结果输出 3 段式中文业务报告 |
| 接口路由 | `src/ai_chat_demo/analysis/routes.py` | `/api/analysis/upload` 与 `/api/analysis/ask` |
| 前端页面 | `frontend/src/views/AnalysisView.vue` | 文件上传、画像折叠、示例提问、多态表格与代码展示 |

### 验收要点

- [x] 支持 CSV 与 Excel 多编码解析，识别缺失率与列类型
- [x] 生成 pandas 代码在受限沙箱执行，报错可自动重试修复
- [x] 报告数字严格来自真实计算结果，可展开代码核验口径
- [x] 40 行多维度测试数据集 `test_sales.csv` 端到端跑通

### 测试数据与演示脚本

- 示例数据集：[`test_sales.csv`](test_sales.csv)（40 条订单记录，覆盖 4 个大区、3 个渠道、6 款商品与退货/缺失值样例）
- 3 分钟演示录屏脚本：[`docs/demo_script.md`](docs/demo_script.md)

### 界面截图

![作品三：AI 数据分析助手](docs/screenshots/work3_analysis.png)

## 接口参考

### 系统

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 版本信息 |
| GET | `/health` | 健康检查，含数据库连通性与文档计数 |

### 会话与消息（`/api/v1`）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/sessions` | 创建会话 |
| GET | `/sessions` | 会话列表 |
| GET | `/sessions/{session_id}` | 会话详情 |
| POST | `/sessions/delete/{session_id}` | 删除会话 |
| POST | `/messages` | 追加消息 |
| GET | `/sessions/{session_id}/messages` | 历史消息 |

### 知识库（`/api/v1`）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/documents/upload` | 上传并入库，触发解析切片与向量化 |
| GET | `/documents` | 文档列表 |
| POST | `/rag/ask` | 提问，返回回答与引用来源 |

### 业务（`/api/v1`）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/orders` | 创建订单 |
| GET | `/orders/{order_id}` | 查询订单 |
| GET | `/inventory/{product_name}` | 查询库存 |

### 数据分析（`/api/analysis`）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/upload` | 上传 CSV / Excel，返回 `dataset_id` 与数据画像 |
| POST | `/ask` | 基于 `dataset_id` 提问，返回 pandas 代码、计算结果与分析报告 |

### 兼容接口（`/api`）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/chat` | 非流式对话 |
| POST | `/chat/stream` | 流式对话（SSE） |
| POST | `/extract` | 结构化抽取 |
| POST | `/business` | 业务助手（Tool Calling） |
| POST | `/documents/upload` / `/documents/list` / `/documents/delete/{doc_id}` | 旧版文档管理 |

## 数据模型

```mermaid
erDiagram
    users ||--o{ sessions : owns
    sessions ||--o{ messages : contains
    documents ||--o{ document_chunks : splits_into
    products ||--o{ orders : referenced_by

    users {
        int id PK
        string username
    }
    sessions {
        int id PK
        int user_id FK
        string title
        timestamp created_at
    }
    messages {
        int id PK
        int session_id FK
        string role
        text content
        timestamp created_at
    }
    documents {
        int id PK
        string filename
        int chunk_count
        timestamp created_at
    }
    document_chunks {
        int id PK
        int document_id FK
        text content
        vector embedding
    }
    products {
        int id PK
        string name
        int stock
    }
    orders {
        int id PK
        string product_name
        int quantity
        timestamp created_at
    }
```

建表脚本见 `docs/schema.sql`，包含 `vector` 扩展初始化与全部表结构，容器启动时由 `scripts/entrypoint.sh` 自动执行。

## 可观测性

日志统一输出到 stdout（12-factor：日志是事件流，文件由平台收集），格式为：

```
2026-11-16 14:06:31 INFO    [ai_chat_demo.app]        POST /api/business -> 200 (14501.7ms)
2026-11-16 14:06:19 INFO    [ai_chat_demo.llm_client] 执行工具 check_inventory 参数={"product_name":"显示器"}
2026-11-16 14:08:06 WARNING [ai_chat_demo.llm_client] 上游 5xx 错误（status=502），第 1 次重试
```

| 层级 | 记录内容 | 回答的问题 |
|---|---|---|
| 请求层 | 方法、路径、状态码、耗时 | 哪个接口慢 |
| 工具层 | 工具名、参数前 200 字符 | 模型调了什么、查了谁 |
| 重试层 | 重试次数、上游状态码 | 为什么某段时间整体变慢 |

设计约束：

- 启动时清空 root handlers，避免 uvicorn 与 `basicConfig` 叠加导致单条日志重复输出
- 关闭 uvicorn 访问日志，请求日志只保留中间件这一个来源
- 第三方库（`httpx` / `httpx2`）降至 WARNING，避免单次 LLM 调用刷屏淹没业务日志
- 只记录「发生了什么」，不记录消息正文与密钥

调整级别无需改代码：

```bash
LOG_LEVEL=DEBUG docker compose up -d --force-recreate backend
```

查看日志：

```bash
docker compose logs -f backend
docker compose logs --tail 100 backend
docker compose logs backend | grep WARNING
```

## 备份与恢复

备份同时覆盖 PostgreSQL 与 `/app/data`（SQLite 业务库与向量库），默认保留最近 14 份。

```powershell
# Windows
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\backup.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\restore.ps1 -Latest
```

```bash
# Linux
./scripts/backup.sh
./scripts/restore.sh
```

```bash
# 定时备份（每天 03:00）
0 3 * * * cd /opt/ai-chat-demo && ./scripts/backup.sh >> /var/log/aichat-backup.log 2>&1
```

恢复会 `DROP` 并重建数据库，当前数据被覆盖。演练时必须验证行数或业务数据，而非仅看退出码：`pg_dump` 需带 `--if-exists`，否则导入空库时首条 `DROP TABLE` 即报错，配合 `ON_ERROR_STOP=1` 会在第一条语句处中止，脚本表面正常但一行数据未进。

## 部署

### 公网演示（临时隧道，零成本）

```powershell
cloudflared tunnel --url http://localhost:5173 --no-autoupdate
```

隧道指向前端 5173 而非后端 8000，由 nginx 反代 `/api`，前端与接口同源，无需处理 CORS。输出中的 `https://*.trycloudflare.com` 地址可被外部设备访问。

临时隧道无可用性保证，地址每次重启都会变化，仅适用于演示与验收。

### 生产部署

需域名与云服务器时使用 Caddy 自动签发并续期证书：

```
你的域名.com {
    reverse_proxy localhost:5173
}
```

安全清单：

- 云安全组仅开放 `22` / `80` / `443`，**不开放 5432**
- 生产环境将 compose 端口改为 `127.0.0.1:5432:5432`，仅本机可连
- `.env` 权限设为 `600`，不入库

完整方案见 [`docs/deploy.md`](docs/deploy.md)。

## 测试

```bash
# 全部单元测试（容器内执行，依赖与运行环境一致）
docker exec ai-chat-backend uv run python -m unittest discover -s tests

# 分项
uv run python -m unittest tests.test_tools -v    # 工具调用与库存扣减
uv run python -m unittest tests.test_rag -v      # 解析、切片、检索
uv run python -m unittest tests.test_pg_api -v   # /api/v1 路由
uv run python tests/test_questions.py            # 20 个知识库问题回归
uv run python tests/test_analysis.py             # AI 数据分析助手端到端验证
```

## 项目结构

```
ai-chat-demo/
├── main.py                       # 本地开发入口（uvicorn，绑定 127.0.0.1）
├── Dockerfile                    # 后端镜像
├── docker-compose.yml            # db + backend + frontend 编排
├── .env.example                  # 环境变量模板
├── pyproject.toml
├── src/ai_chat_demo/
│   ├── app.py                    # FastAPI 装配、请求日志中间件、业务路由
│   ├── cli.py                    # 容器入口（0.0.0.0，可用 APP_HOST/APP_PORT 覆盖）
│   ├── llm_client.py             # LLM 客户端：流式 / 非流式 / 工具调用 / 重试
│   ├── logging_config.py         # 统一日志配置
│   ├── database.py               # SQLite 数据访问与建表
│   ├── tools.py                  # 工具 Schema 与执行分发
│   ├── pg_db.py                  # PostgreSQL 连接池
│   ├── pg_models.py              # Pydantic 分层 Schema
│   ├── pg_service.py             # 业务服务层
│   ├── pg_routes.py              # /api/v1 路由层
│   ├── analysis/
│   │   ├── loader.py             # CSV/Excel 加载与数据画像
│   │   ├── executor.py           # pandas 代码生成、受限沙箱执行与自愈重试
│   │   ├── report.py             # 基于真实结果的业务报告生成
│   │   └── routes.py             # /api/analysis 上传与问答接口
│   └── rag/
│       ├── parser.py             # 文档解析
│       ├── chunker.py            # 切片（overlap + 句边界对齐）
│       ├── embedding.py          # 向量化接口 + 本地兜底
│       ├── vector_store.py       # SQLite 向量库（兼容路径）
│       └── pipeline.py           # ingest / search / answer
├── frontend/
│   ├── Dockerfile                # 多阶段构建：Node 构建 → nginx 静态服务
│   ├── nginx.conf                # 静态资源 + Vue Router fallback + /api 反代
│   └── src/
│       ├── api/api-v1.js         # /api/v1 请求封装
│       ├── router/index.js
│       └── views/                # 对话、知识库、业务助手、数据分析、抽取等页面
├── docs/
│   ├── schema.sql                # PostgreSQL + pgvector 建表脚本
│   ├── deploy.md                 # 部署、日志、备份、故障排查
│   ├── rag_comparison.md         # 手写 RAG 与 FastGPT 方案对比
│   ├── demo_script.md            # 3 分钟作品集演示录屏脚本
│   └── screenshots/              # 三大作品界面截图
├── scripts/
│   ├── entrypoint.sh             # 等待数据库就绪 → 执行建表 → 启动服务
│   ├── backup.ps1 / restore.ps1  # Windows 备份与恢复
│   └── backup.sh  / restore.sh   # Linux 备份与恢复
├── tests/                        # 工具、RAG、路由、知识库问题回归
└── data/knowledge/               # 内置示例文档
```

## 已知限制

- **流式与工具调用未合并**：工具调用走非流式路径，流式下 `tool_calls` 为增量分片（`id` 在首个 chunk，`arguments` 分散在后续 chunk），需额外累积拼接。
- **重试逻辑存在三份实现**：`chat_stream` / `achat_stream` / `chat_with_tools` 各自实现了一遍，调整重试策略需同步修改三处。
- **上游故障仍返回 HTTP 200**：异常被捕获并转换为中文提示文本，监控无法通过状态码感知故障，应改为抛出异常并由路由层映射为 502。
- **`tests/test_rag_qa.py` 缺少依赖声明**：该文件依赖 `sentence_transformers`，未写入 `pyproject.toml`，容器内 `uv sync --frozen` 不会安装。生产路径使用本地确定性向量，不受影响。
- **无身份认证**：当前用户体系仅用于数据隔离，未接入登录与令牌校验，公网暴露前需补充。

## 许可证

MIT