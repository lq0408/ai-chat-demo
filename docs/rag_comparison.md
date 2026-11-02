# 手写 RAG vs FastGPT Free 对比

## 概述

第 6 周「企业 AI 知识库」完成了两种方案的实现：

1. **手写 RAG**（`src/ai_chat_demo/rag/`）：纯 Python + SQLite + Qwen，从零实现文档解析→切片→向量化→检索→问答全链路。
2. **FastGPT Free**（`docker-compose.fastgpt.yml`）：基于 Docker 部署的开源企业级知识库平台，提供 Web 管理界面和 API 接口。

本文对比两种方案，帮助理解 RAG 系统的设计权衡。

---

## 一、架构对比

| 维度 | 手写 RAG | FastGPT Free |
|------|----------|--------------|
| 实现语言 | Python | Node.js + Go + Python |
| 前端 | Gradio（简易 Web UI） | Vue 3（企业级 Web 管理界面） |
| 数据库 | SQLite（文档 + 向量 JSON） | MongoDB + Redis + pgvector + MinIO |
| 向量存储 | SQLite + Python 余弦相似度 | pgvector / Milvus / pgvector 等多种向量库 |
| 部署方式 | `uv run python main.py`（单进程） | Docker Compose（多容器编排） |
| 资源占用 | < 512 MB 内存 | 2 GB+ 内存 |
| 启动时间 | 秒级 | 分钟级（多容器启动） |

### 1.1 手写 RAG 架构

```
文档 → parser.py（解析） → chunker.py（切片） → embedding.py（向量化）
                                 ↓
                        vector_store.py（SQLite 存储）
                                 ↓
                        pipeline.py（检索 + Qwen 生成）
                                 ↓
                        Gradio Web 界面（问答 + 引用来源）
```

优点：代码透明，每一步都可见，方便理解 RAG 原理。

### 1.2 FastGPT Free 架构

```
用户上传文档 → FastGPT 后端（Node.js） → 文档解析 → 切片 → Embedding
                                ↓
                        向量库（pgvector / Milvus）
                                ↓
                        用户提问 → 检索 → LLM 生成答案
                                ↓
                        Vue 3 Web 管理界面（文档管理、对话历史、API 密钥等）
```

优点：功能完整，开箱即用，适合生产环境。

---

## 二、功能对比

| 功能 | 手写 RAG | FastGPT Free | 说明 |
|------|----------|--------------|------|
| 文档导入 | ✅ 支持 .txt/.md | ✅ 支持多种格式 | FastGPT 支持更多文件类型 |
| 文本切片 | ✅ 滑动窗口 + overlap | ✅ 可配置切片策略 | FastGPT 更灵活 |
| 向量化 | ✅ 本地兜底 / Qwen Embedding | ✅ 多种 Embedding 模型 | FastGPT 模型选择更多 |
| 向量检索 | ✅ Top-K 余弦相似度 | ✅ pgvector / Milvus 索引 | FastGPT 检索性能更高 |
| 多轮对话 | ❌ 不支持 | ✅ 支持对话历史 | FastGPT 有会话管理 |
| 用户权限 | ❌ 不支持 | ✅ 多租户 / API 密钥 | FastGPT 适合企业 |
| 文档版本 | ❌ 不支持 | ✅ 支持版本管理 | FastGPT 更完善 |
| 引用来源 | ✅ 显示片段 + 分数 | ✅ 显示引用来源 | 两者都支持 |
| 流式输出 | ❌ 不支持 | ✅ 支持 | FastGPT 体验更好 |
| Web 界面 | ⚠️ Gradio 基础版 | ✅ Vue 3 专业版 | FastGPT 更适合演示 |
| API 接口 | ❌ 仅 Gradio | ✅ REST API | FastGPT 可集成到其他系统 |

---

## 三、代码复杂度对比

### 手写 RAG 代码量

```
src/ai_chat_demo/rag/
├── parser.py      ~50行   文档解析
├── chunker.py     ~80行   文本切片
├── embedding.py   ~140行  向量化（含余弦相似度）
├── vector_store.py ~140行 SQLite 向量库
└── pipeline.py    ~100行  管道编排（ingest/search/answer）
共计约 500 行 Python 代码
```

### FastGPT Free 代码量

FastGPT 是一个完整的开源项目，前后端代码量级：

- 前端（Vue 3）：数万行
- 后端（Node.js/Go）：数万行
- 总计：数十万行

**对比意义**：手写 RAG 适合学习原理，FastGPT 适合生产使用。

---

## 四、成本对比

| 成本项 | 手写 RAG | FastGPT Free |
|--------|----------|--------------|
| 软件许可 | ¥0（开源） | ¥0（开源） |
| 服务器资源 | 极低（单进程 Python） | 较高（Docker 多容器） |
| 向量模型 API | 按需调用（OpenRouter/Qwen） | 按需调用（OpenRouter/Qwen） |
| 运维成本 | 低（无需 Docker 知识） | 中（需 Docker + 容器编排知识） |
| 总体成本 | ¥0（本地运行） | ¥0+ 服务器成本 |

---

## 五、适用场景对比

| 场景 | 推荐方案 | 理由 |
|------|----------|------|
| 个人学习 RAG 原理 | 手写 RAG | 代码透明，每一步可调试 |
| 课程作业 / 演示 Demo | 手写 RAG | 快速启动，无需复杂部署 |
| 企业级知识库产品 | FastGPT Free | 功能完整，支持多租户、权限、版本 |
| 客户现场演示 | FastGPT Free | Web 界面专业，体验更好 |
| 大规模文档（>1万条片段） | FastGPT Free | 向量库索引，检索性能高 |
| 快速原型验证 | 手写 RAG | 代码少，修改快 |

---

## 六、第 6 周验收对照

计划书第 6 周验收标准：

| 验收项 | 手写 RAG | FastGPT Free |
|--------|----------|--------------|
| 至少导入 5 个文档 | ✅ 已验证 | ✅ 支持 |
| 能提出问题 | ✅ 已验证 | ✅ 支持 |
| 能检索相关内容 | ✅ 已验证 | ✅ 支持 |
| AI 基于知识库回答 | ✅ 已验证（Qwen） | ✅ 支持 |
| 能显示引用来源 | ✅ 已验证 | ✅ 支持 |
| 至少 20 个测试问题 | ✅ 21 个全部通过 | ⭕ 需在 Web 界面验证 |
| 有手写 RAG 版本 | ✅ 已完成 | ❌ 不适用 |
| 有 FastGPT Free 版本 | ❌ 不适用 | ✅ 已部署 |
| 能现场演示 | ✅ Gradio 界面 | ✅ Vue 3 界面 |

---

## 七、建议与总结

### 学习路径建议

1. **第 5-6 周**：优先用手写 RAG 理解原理，完成计划书验收。
2. **第 7 周后**：如需做商业 Demo，可部署 FastGPT Free 作为生产版本。
3. **两者并行**：手写 RAG 用于学习和定制，FastGPT 用于客户演示和交付。

### 核心结论

> **手写 RAG 是为了“懂原理”，FastGPT 是为了“做产品”。**

- 如果你想理解 RAG 到底是怎么工作的，写手写 RAG。
- 如果你要给客户做一个可交付的知识库产品，用 FastGPT Free。
- 第 6 周的验收重点是“理解 RAG 全链路”，手写 RAG 已经充分满足这个目标。

---

## 八、附录：如何切换使用

### 使用手写 RAG

```bash
uv run python main.py
# 浏览器打开 http://127.0.0.1:8000，切到「知识库问答」Tab
```

### 使用 FastGPT Free

```bash
docker compose -f docker-compose.fastgpt.yml up -d
# 浏览器打开 http://localhost:3000
```

两者可以并行运行，互不冲突。

---

*文档更新：2026年11月*
