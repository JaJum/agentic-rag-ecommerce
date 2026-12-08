# Agentic RAG 评测报告 v2（多臂 / 多次 / 质量代理）

- 生成时间：2026-12-08 14:21:19
- 模型：`qwen3.8-flash`（mock=False）
- 检索：`bm25` / embedding=`none` / rerank=`none`
- 数据集：`cases-48/products-72/sha-0c81b1bf`，48 条，runs=3，split=all
- 本次 arms：agent, rag_fast
- 质量指标说明：引用精度/覆盖率、句子支持度、关键词召回、答案相关性均为**词法代理**，不是 LLM-as-judge；chitchat/拒答不计入质量均值。

## 1. 多臂结果

| Arm | Split | 任务完成 | 路由 | 工具 | 引用精度 | 句子支持 | 关键词召回 | 步数 | P50 / P95 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| agent | all | 79.9% ± 1.0pp | 100.0% ± 0.0pp | 88.9% ± 1.0pp | 96.7% ± 0.1pp | 94.0% ± 0.9pp | 85.2% ± 1.3pp | 0.7 ± 0.0 | 3477.3 ± 72.4 / 12975.7 ± 1967.4 |
| agent | dev | 77.2% ± 1.2pp | 100.0% ± 0.0pp | 88.6% ± 1.2pp | 95.8% ± 0.2pp | 94.0% ± 0.5pp | 84.6% ± 1.7pp | 0.6 ± 0.0 | 3156.3 ± 177.0 / 12875.0 ± 2023.5 |
| agent | holdout | 90.0% ± 0.0pp | 100.0% ± 0.0pp | 90.0% ± 0.0pp | 100.0% ± 0.0pp | 94.1% ± 2.5pp | 87.5% ± 0.0pp | 1.0 ± 0.0 | 2630.7 ± 1374.9 / 11563.3 ± 1256.1 |
| rag_fast | all | 33.3% ± 0.0pp | 37.5% ± 0.0pp | 50.0% ± 0.0pp | 100.0% ± 0.0pp | 97.2% ± 0.0pp | 34.3% ± 0.0pp | 0.0 ± 0.0 | 3.0 ± 0.0 / 2347.0 ± 143.5 |
| rag_fast | dev | 28.9% ± 0.0pp | 34.2% ± 0.0pp | 50.0% ± 0.0pp | 100.0% ± 0.0pp | 100.0% ± 0.0pp | 29.6% ± 0.0pp | 0.0 ± 0.0 | 3.0 ± 0.0 / 2066.3 ± 176.5 |
| rag_fast | holdout | 50.0% ± 0.0pp | 50.0% ± 0.0pp | 50.0% ± 0.0pp | 100.0% ± 0.0pp | 91.7% ± 0.0pp | 50.0% ± 0.0pp | 0.0 ± 0.0 | 4.3 ± 1.9 / 2242.7 ± 258.8 |
- agent：errors=0，empty_answers=0
- rag_fast：errors=0，empty_answers=0

## 2. Agent vs 纯 RAG 基线

- 任务完成率：Agent `0.799` vs 纯 RAG `0.333`（差值 `+0.465`）
- P95 延迟 (ms)：Agent `12975.667` vs 纯 RAG `2347.000`（差值 `+10628.667`）
- 平均工具步数：Agent `0.715` vs 纯 RAG `0.000`（差值 `+0.715`）

## 3. 失败案例（agent / all / 最后一次运行）

| ID | 问题 | 期望路由 | 实际路由 | 期望工具 | 实际工具 | 原因 |
| --- | --- | --- | --- | --- | --- | --- |
| C06 | 时界 Ultra 2 的续航是几天 | 单跳知识 | 单跳知识 | - | - | 关键词 |
| C13 | 星河 X6 和 X6 Pro 哪个电池更大 | 多跳对比 | 多跳对比 | compare_products | compare_products | 关键词 |
| C15 | 时界 Watch S 和 Watch Pro 怎 | 多跳对比 | 多跳对比 | compare_products | compare_products,search_knowledge_base | 多调 |
| C17 | 星河平板 T10 和 T11 哪个更值得买 | 多跳对比 | 多跳对比 | compare_products | compare_products | 关键词 |
| C18 | 护眼台灯 A1 和 A2 对比 | 多跳对比 | 多跳对比 | compare_products | compare_products,search_knowledge_base | 多调 |
| C22 | ORD-20260912-0003 什么时候发货 | 业务办理 | 业务办理 | check_order_status | check_order_status,get_after_sales_policy | 多调 |
| C36 | 删除订单 ORD-20260905-0001 | 业务办理 | 业务办理 | - | check_order_status,get_after_sales_policy,escalate_to_human | 多调 |
| C40 | X5 和 X5 Pro 哪个好 | 多跳对比 | 多跳对比 | compare_products | compare_products | 关键词 |
| C42 | What is the price of 星河  | 单跳知识 | 单跳知识 | - | - | 关键词 |
| C48 | 风语者 Air Pro 和 Studio 哪个降 | 多跳对比 | 多跳对比 | compare_products | compare_products,search_knowledge_base | 多调/关键词 |

## 4. 复现命令

```bash
# Lite 冒烟（无 Key）
cd backend && python scripts/eval_suite.py --arms agent,rag_fast --runs 1 --limit 6

# 全量真实 LLM：多臂 × 3 次
cd backend && python scripts/eval_suite.py --arms all --runs 3 --split all
```

> dev/holdout 按 case id 的 sha256 固定划分；holdout 不参与日常调参。
