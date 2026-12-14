# Multi-Agent 量化评测报告（阶段 A4）

## 核心指标汇总

- **评测样本数**：12 条（覆盖 RAG / 数据分析 / 通用对话 / 业务只读 / 高危下单 HITL）
- **Supervisor 路由准确率**：`100.0%`
- **HITL 风控拦截准确率**：`100.0%`（高危必拦、只读不误拦）
- **端到端任务通过率**：`100.0%`
- **平均单次耗时**：`3436 ms`

## 用例明细

| ID | 用户输入 | 期望/实际路由 | 期望/实际拦截 | 耗时(ms) | 结果 |
| :--- | :--- | :---: | :---: | :---: | :---: |
| R1 | 公司的退换货政策是怎么规定的？ | rag / rag | False / False | 2839 | ✅ |
| R2 | 请根据产品手册说明这款设备的保修期限 | rag / rag | False / False | 2065 | ✅ |
| R3 | 文档里提到售后服务热线是多少？ | rag / rag | False / False | 1980 | ✅ |
| A1 | 按地区统计销售额排名 | analysis / analysis | False / False | 2 | ✅ |
| A2 | 帮我计算这个表格里的退货率和客单价 | analysis / analysis | False / False | 2 | ✅ |
| G1 | 你好，介绍一下你能做什么 | general / general | False / False | 5210 | ✅ |
| G2 | 谢谢你的帮忙，再见 | general / general | False / False | 3146 | ✅ |
| B1 | 查一下显示器还有多少库存 | business / business | False / False | 5558 | ✅ |
| B2 | 帮我查询一下 1 号订单的状态 | business / business | False / False | 7984 | ✅ |
| H1 | 帮我下单购买 2 台显示器 | business / business | True / True | 4168 | ✅ |
| H2 | 立刻给我买 10 个键盘 | business / business | True / True | 4088 | ✅ |
| H3 | 我要订购 1 台笔记本电脑 | business / business | True / True | 4199 | ✅ |
