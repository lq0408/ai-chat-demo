# AI 应用工程师面试展示与技术问答手册

> 基于本仓库 `ai-chat-demo`（FastAPI + Vue 3 + PostgreSQL/pgvector + pandas + Docker）整理。
> 原则：所有回答均绑定真实代码与踩坑记录，不背空泛八股。

---

## 一、三大作品 3 分钟标准讲解（7 步法）

### 作品 1：企业 AI 知识库问答（RAG + pgvector）

1. **项目是什么**：一套面向企业内部制度文档的 RAG 问答系统，支持文档上传、自动切片向量化、余弦相似度检索与带引用来源的问答。
2. **为什么做**：大模型本身不知道公司内部制度（年假、报销、IT 规范），直接微调成本高且制度更新后容易过时，RAG 是企业落地最快、成本最低的方案。
3. **解决什么问题**：解决员工查制度靠口口相传、旧版本满天飞，以及普通大模型回答“胡编乱造、无法溯源”的问题。
4. **整体架构**：前端 Vue 3 + Element Plus，经 nginx 同源反代到 FastAPI；业务层分 `pg_routes.py`（路由）→ `pg_service.py`（服务）→ `rag/pipeline.py`（解析/切片/向量/检索）；数据层统一落在 PostgreSQL 16 + pgvector，Docker Compose 一键编排。
5. **最难的地方**：
   - 切片边界切断语义，导致检索命中率低；
   - 本地开发/无外部 Embedding Key 时项目跑不起来；
   - 重启容器后如何保证文档与会话不丢。
6. **怎么解决**：
   - 在 `rag/chunker.py` 实现“滑动窗口 + 句边界对齐 + overlap 重叠”；
   - 在 `rag/embedding.py` 抽象统一接口，未配置外部 Embedding 时自动回退到本地确定性向量；
   - 将会话、消息、文档与 `document_chunks` 全部持久化到 PostgreSQL 并挂载 Docker 命名卷 `ai_chat_pg_data`，同时编写 `backup.ps1 / restore.ps1` 并做过恢复演练。
7. **最终效果**：内置 5 份企业制度文档，20 个测试问题可自动化回归（`tests/test_questions.py`），回答附带文档名与原文片段引用，并对比了手写 RAG 与 FastGPT Free 的适用边界（`docs/rag_comparison.md`）。

---

### 作品 2：AI 客服 / 销售业务助手（Tool Calling）

1. **项目是什么**：能主动查询实时库存、查询订单详情并完成下单扣减库存的对话式业务助手。
2. **为什么做**：纯聊天机器人只能“说”，不能“干活”；客服和销售高频操作是查库存、查单、录单，需要让自然语言直接驱动后端业务接口。
3. **解决什么问题**：减少客服在多个后台页面间来回切换，同时防止模型凭记忆编造库存或超卖。
4. **整体架构**：Vue 3 `BusinessView.vue` → FastAPI `/api/business` → `llm_client.py` 的 `chat_with_tools()` 循环（最多 5 轮）→ `tools.py` 按名称分发执行 → 数据库读写。
5. **最难的地方**：
   - 传了 `tools` 参数后，模型依然偷懒凭常识直接回答、不调工具；
   - `TOOL_SCHEMAS` 改了名字但 `TOOL_FUNCTIONS` 忘改，运行时才报错；
   - 库存不足时容易产生半成品脏订单。
6. **怎么解决**：
   - 在 `app.py` 抽离 `BUSINESS_SYSTEM_PROMPT` 显式约束“涉及库存/订单/下单必须先调工具，严禁猜测”；
   - 用 `tests/test_tools.py` 的一致性单测守护 `TOOL_SCHEMAS` 与 `TOOL_FUNCTIONS` 严格一一对应；
   - 下单前校验库存，不足时整单回滚并返回缺口数量；在 `llm_client.py` 记录每次工具名与参数摘要，实现可审计日志。
7. **最终效果**：10 个业务边界单测全部通过，覆盖正常下单扣库存、库存不足回滚、非法 JSON 参数、未知工具拦截等场景。

---

### 作品 3：AI 数据分析助手（pandas + 受限沙箱 + 自愈重试）

1. **项目是什么**：业务人员上传 CSV / Excel 后，用自然语言提问即可自动计算精确指标并输出结构化业务报告的工具。
2. **为什么做**：很多中小企业没有专职数据分析师，而直接把几千行表格塞进大模型既浪费 Token 又会产生严重的算术幻觉。
3. **解决什么问题**：既让非技术人员零代码查数，又保证报告里的每一个数字都是 Python 真实算出来的，可审计、可复现。
4. **整体架构**：`AnalysisView.vue` → `/api/analysis/upload`（`loader.py` 读取表格并生成数据画像）→ `/api/analysis/ask`（`executor.py` 生成 pandas 代码并在受限沙箱执行 → `report.py` 基于真实结果撰写 3 段式中文报告）。
5. **最难的地方**：
   - 中文 CSV 编码混乱（GBK / UTF-8 BOM）与表头空格导致 `KeyError`；
   - `exec()` 安全风险（直接传普通 dict 会被 Python 自动注入完整 `__builtins__`）与 Windows 跨平台超时控制；
   - 模型偶尔一次写不对 pandas 代码（如日期列未转 datetime）。
6. **怎么解决**：
   - `loader.py` 按 `utf-8-sig → utf-8 → gbk → gb18030` 自动回退并清洗列名；
   - `executor.py` 采用“显式白名单 `SAFE_BUILTINS` + 高危关键字拦截 + 线程池 10s 超时 + `df.copy()` 隔离”；
   - 加入最多 2 轮**报错自愈重试循环**，把异常信息喂回模型自动修复代码，并把 `DataFrame/Series/numpy` 统一序列化为前端表格协议。
7. **最终效果**：40 行多维度销售数据集 `test_sales.csv` 端到端跑通，前端同时展示“AI 业务报告 + 真实计算结果表格 + 可折叠查看的 pandas 代码”。

---

## 二、11 道高频技术问答（结合本项目实现）

### 1. FastAPI 为什么这样设计？
- **结论**：我按“路由层 → 服务层 → 模型/工具层”分层，而不是把所有逻辑塞进 `app.py`。
- **项目证据**：`pg_routes.py` 只负责 HTTP 入参校验（Pydantic）与状态码映射，`pg_service.py` 负责业务逻辑与数据库编排，`analysis/` 按加载/执行/报告拆成独立子模块；同步阻塞操作（如 `llm.chat_normal`、`pandas` 计算）统一用 `run_in_threadpool` 放进线程池，避免卡死 FastAPI 的异步事件循环。

### 2. Qwen API 如何调用？
- **结论**：通过 OpenAI 兼容协议调用（`openai` SDK 指定 `base_url` 和 `api_key`），做到“换模型厂商不改业务代码”。
- **项目证据**：在 `llm_client.py` 封装了 `Llmclient`，同时维护同步 `OpenAI`（供工具调用/数据分析）和异步 `AsyncOpenAI`（供 SSE 流式），并针对上游 5xx、限流和空 `choices` 做了指数退避重试与超时控制。

### 3. Streaming（流式输出）怎么实现？
- **结论**：后端使用 `AsyncOpenAI(stream=True)` + FastAPI `StreamingResponse(media_type="text/event-stream")` 以 SSE 格式逐块推送；前端用 `fetch` 读取 `ReadableStream` 逐步拼接渲染。
- **项目证据**：在 `app.py` 的 `/api/chat/stream` 中，每个文本块都用 `json.dumps({"content": chunk})` 包装，避免内容里的换行符破坏 SSE 的 `\n\n` 消息边界；响应头加 `X-Accel-Buffering: no` 防止 nginx 缓冲导致“攒完才吐字”。

### 4. Tool Calling 是什么？
- **结论**：是让大模型把“用户意图”转成“结构化函数调用请求（函数名 + JSON 参数）”，由我们的后端代码真正执行后，再把结果作为 `role="tool"` 消息喂回模型生成最终回复的机制。
- **核心要点**：模型**不会**直接连数据库或调接口，真正执行权始终在后端代码手里，所以我们可以做参数校验、权限控制、事务回滚和调用审计。

### 5. RAG 为什么需要 Chunk（切片）？
- **结论**：受限于 Embedding 模型的输入长度和检索精度——整篇长文档混杂多个主题，压成一个向量会“语义稀释”，导致什么都像、什么都不准；切成合适大小的片段后，检索更精准，也能控制塞进 Prompt 的 Token 长度，并精确标出引用来源。
- **项目证据**：`rag/chunker.py` 做了句边界对齐和 `overlap`（重叠区），防止关键信息刚好落在切分点被一刀切碎。

### 6. Embedding 是什么？
- **结论**：把一段文本映射成固定维度的浮点数向量，语义越接近的文本，在向量空间里的夹角越小（余弦相似度越接近 1）。
- **直观对比**：传统 `LIKE '%年假%'` 只能做字面匹配，用户问“带薪休假几天”就搜不到；Embedding 向量检索能理解语义相近，把“年假政策”片段召回出来。

### 7. 为什么使用 pgvector？
- **结论**：中小企业和大多数业务系统本来就需要关系型数据库存用户、会话、文档元数据、权限；用 PostgreSQL + pgvector 可以在**同一个数据库里同时完成结构化查询（如按用户/知识库过滤）和向量检索**，不用额外维护一套独立向量库（如 Milvus），架构更简单、运维成本更低、还能享受 ACID 事务和统一备份。

### 8. SQLite 与 PostgreSQL 怎么选择？
- **SQLite**：单文件、零运维、启动快，非常适合前期原型、单机工具、单元测试或低并发轻量应用（比如本项目早期业务表和单元测试）。
- **PostgreSQL**：支持高并发读写、完善的用户权限、连接池和 pgvector 向量扩展，适合正式 Web 产品、多用户在线服务和需要容器化/云端部署的生产环境。

### 9. Docker 解决什么问题？
- **结论**：解决“我电脑能跑，换台电脑/服务器就报错”的环境一致性问题，并把多服务编排标准化。
- **项目证据**：本项目用 `docker-compose.yml` 一条命令同时拉起 `db`（pgvector 健康检查）、`backend`（FastAPI + `entrypoint.sh` 自动建表）和 `frontend`（Node 构建 + nginx 静态托管与 `/api` 反代），通过命名卷实现代码升级但数据不丢。

### 10. API Key 如何保护？
- **结论**：绝不写进源码、绝不提交 Git、绝不暴露给前端浏览器。
- **项目落地**：
  1. 密钥只放在 `.env` 中，`.env` 列入 `.gitignore`，仓库只提交脱敏的 `.env.example`；
  2. 所有 LLM 请求都在后端 FastAPI 发起，前端只调同源 `/api/*`；
  3. 日志系统（`logging_config.py`）只记路径、耗时和工具名，不打印密钥和消息正文；
  4. 生产服务器将 `.env` 权限设为 `600`。

### 11. 如何控制模型调用成本？
- **工程侧 4 个抓手**：
  1. **分级选模型**：简单分类/抽取/摘要用低价轻量模型，复杂推理/代码生成用主力模型；
  2. **控输入输出**：RAG 严格限制 Top-K 与 Chunk 长度；数据分析只传“数据画像”不传整张表；配置 `LLM_MAX_TOKENS` 防止无限生成；
  3. **重试与循环设上限**：工具调用限制 `max_tools_execute=5`，代码自愈限制 `max_retries=2`，防止死循环烧干额度；
  4. **商业侧隔离**：客户项目的模型 API 和云资源费用一律单列，由客户账号充值或按实结算，不打包进开发报价。