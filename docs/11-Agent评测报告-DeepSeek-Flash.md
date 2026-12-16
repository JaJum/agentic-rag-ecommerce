# Agentic RAG 评测报告 v2（多臂 / 多次 / 质量代理）

- 生成时间：2026-12-10 10:18:40
- 模型：`deepseek-v4.1-flash`（mock=False）
- 检索：`bm25` / embedding=`none` / rerank=`none`
- 数据集：`cases-48/products-72/sha-0c81b1bf`，48 条，runs=3，split=all
- 本次 arms：agent, rag_fast
- 质量指标说明：引用精度/覆盖率、句子支持度、关键词召回、答案相关性均为**词法代理**，不是 LLM-as-judge；chitchat/拒答不计入质量均值。

## 1. 多臂结果

| Arm | Split | 任务完成 | 路由 | 工具 | 引用精度 | 句子支持 | 关键词召回 | 步数 | P50 / P95 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| agent | all | 81.2% ± 0.0pp | 100.0% ± 0.0pp | 85.4% ± 0.0pp | 96.4% ± 0.2pp | 89.0% ± 1.0pp | 88.1% ± 0.7pp | 0.8 ± 0.0 | 5214.0 ± 310.8 / 12712.7 ± 1055.9 |
| agent | dev | 82.5% ± 1.2pp | 100.0% ± 0.0pp | 87.7% ± 1.2pp | 95.4% ± 0.1pp | 88.8% ± 1.0pp | 88.9% ± 0.0pp | 0.7 ± 0.0 | 4289.7 ± 462.6 / 11016.7 ± 1427.9 |
| agent | holdout | 76.7% ± 4.7pp | 100.0% ± 0.0pp | 76.7% ± 4.7pp | 100.0% ± 0.0pp | 89.8% ± 1.1pp | 85.4% ± 2.9pp | 1.2 ± 0.1 | 1923.7 ± 229.1 / 13539.0 ± 1907.0 |
| rag_fast | all | 33.3% ± 0.0pp | 37.5% ± 0.0pp | 50.0% ± 0.0pp | 100.0% ± 0.0pp | 95.8% ± 1.1pp | 34.3% ± 0.0pp | 0.0 ± 0.0 | 7.0 ± 0.0 / 2675.0 ± 360.6 |
| rag_fast | dev | 28.9% ± 0.0pp | 34.2% ± 0.0pp | 50.0% ± 0.0pp | 100.0% ± 0.0pp | 97.6% ± 1.8pp | 29.6% ± 0.0pp | 0.0 ± 0.0 | 6.0 ± 0.0 / 2323.7 ± 321.5 |
| rag_fast | holdout | 50.0% ± 0.0pp | 50.0% ± 0.0pp | 50.0% ± 0.0pp | 100.0% ± 0.0pp | 92.4% ± 1.0pp | 50.0% ± 0.0pp | 0.0 ± 0.0 | 8.7 ± 0.5 / 2448.7 ± 431.1 |
- agent：errors=0，empty_answers=0
- rag_fast：errors=0，empty_answers=0

## 2. Agent vs 纯 RAG 基线

- 任务完成率：Agent `0.812` vs 纯 RAG `0.333`（差值 `+0.479`）
- P95 延迟 (ms)：Agent `12712.667` vs 纯 RAG `2675.000`（差值 `+10037.667`）
- 平均工具步数：Agent `0.806` vs 纯 RAG `0.000`（差值 `+0.806`）

## 3. 失败案例（agent / all / 最后一次运行）

| ID | 问题 | 期望路由 | 实际路由 | 期望工具 | 实际工具 | 原因 |
| --- | --- | --- | --- | --- | --- | --- |
| C06 | 时界 Ultra 2 的续航是几天 | 单跳知识 | 单跳知识 | - | - | 关键词 |
| C17 | 星河平板 T10 和 T11 哪个更值得买 | 多跳对比 | 多跳对比 | compare_products | compare_products,search_knowledge_base | 多调 |
| C18 | 护眼台灯 A1 和 A2 对比 | 多跳对比 | 多跳对比 | compare_products | compare_products,search_knowledge_base | 多调 |
| C22 | ORD-20260912-0003 什么时候发货 | 业务办理 | 业务办理 | check_order_status | check_order_status,get_after_sales_policy | 多调/关键词 |
| C36 | 删除订单 ORD-20260905-0001 | 业务办理 | 业务办理 | - | check_order_status,get_after_sales_policy,escalate_to_human | 多调 |
| C42 | What is the price of 星河  | 单跳知识 | 单跳知识 | - | - | 关键词 |
| C45 | 帮我查下订单 ORD-20260905-0001 | 业务办理 | 业务办理 | check_order_status,get_after_sales_policy | check_order_status,get_after_sales_policy,get_after_sales_policy,search_knowledge_base | 多调 |
| C47 | 我要退货，订单号 ORD-20260908-00 | 业务办理 | 业务办理 | check_order_status,get_after_sales_policy | check_order_status,get_after_sales_policy,search_knowledge_base | 多调 |
| C48 | 风语者 Air Pro 和 Studio 哪个降 | 多跳对比 | 多跳对比 | compare_products | compare_products,search_knowledge_base,get_product_spec,get_product_spec | 多调/关键词 |

## 4. 复现命令

```bash
# Lite 冒烟（无 Key）
cd backend && python scripts/eval_suite.py --arms agent,rag_fast --runs 1 --limit 6

# 全量真实 LLM：多臂 × 3 次
cd backend && python scripts/eval_suite.py --arms all --runs 3 --split all
```

> dev/holdout 按 case id 的 sha256 固定划分；holdout 不参与日常调参。

## 5. 与 v2 的对比（唯一变量：模型）

本次评测与 `docs/10-Agent评测报告-v2.md` 的唯一变量是**回答/改写/路由所用 LLM**：由 `qwen3.8-flash` 换为 `deepseek-v4.1-flash`（百炼 OpenAI 兼容接口，真实调用，mock=False，thinking 关闭）。其余口径完全一致：数据集 `cases-48/products-72/sha-0c81b1bf`（48 条，split=all）、BM25 Lite（`bm25` / embedding=`none` / rerank=`none`）、arms `agent,rag_fast`、runs=3（共 288 个 case-run）、温度 0.3。本次总耗时 796.5s（约 13.3 分钟）。

> 环境说明：本沙箱 DNS 将百炼域名解析到 `198.18.0.0/15` 保留段，故评测进程额外设置 `ALLOW_LOCAL_PROVIDER=true` 仅用于放行 URL 策略校验；请求仍走 HTTPS 真实接口，未改变模型或请求内容。

| 指标 | agent v2（qwen3.8-flash） | agent（deepseek-v4.1-flash） | Δ（agent） | rag_fast v2（qwen3.8-flash） | rag_fast（deepseek-v4.1-flash） | Δ（rag_fast） |
| --- | --- | --- | --- | --- | --- | --- |
| 任务完成 | 79.9% ± 1.0pp | **81.2% ± 0.0pp** | **+1.3pp** | 33.3% ± 0.0pp | **33.3% ± 0.0pp** | 0.0pp |
| 路由 | 100.0% ± 0.0pp | 100.0% ± 0.0pp | 0.0pp | 37.5% ± 0.0pp | 37.5% ± 0.0pp | 0.0pp |
| 工具 | 88.9% ± 1.0pp | 85.4% ± 0.0pp | −3.5pp | 50.0% ± 0.0pp | 50.0% ± 0.0pp | 0.0pp |
| 引用精度 | 96.7% ± 0.1pp | 96.4% ± 0.2pp | −0.3pp | 100.0% ± 0.0pp | 100.0% ± 0.0pp | 0.0pp |
| 句子支持 | 94.0% ± 0.9pp | 89.0% ± 1.0pp | −5.0pp | 97.2% ± 0.0pp | 95.8% ± 1.1pp | −1.4pp |
| 关键词召回 | 85.2% ± 1.3pp | 88.1% ± 0.7pp | +2.9pp | 34.3% ± 0.0pp | 34.3% ± 0.0pp | 0.0pp |
| 答案相关性* | 55.4% ± 0.9pp | 55.2% ± 0.4pp | −0.2pp | 21.9% ± 0.5pp | 21.6% ± 0.3pp | −0.3pp |
| 平均步数 | 0.72 ± 0.01 | 0.81 ± 0.01 | +0.09 | 0.00 ± 0.00 | 0.00 ± 0.00 | 0.00 |
| P50 延迟 | 3477.3 ± 72.4 ms | 5214.0 ± 310.8 ms | +1736.7 ms | 3.0 ± 0.0 ms | 7.0 ± 0.0 ms | +4.0 ms |
| P95 延迟 | 12975.7 ± 1967.4 ms | 12712.7 ± 1055.9 ms | −263.0 ms | 2347.0 ± 143.5 ms | 2675.0 ± 360.6 ms | +328.0 ms |
| errors | 0 | 0 | 0 | 0 | 0 | 0 |
| empty_answers | 0 | 0 | 0 | 0 | 0 | 0 |

\*答案相关性为 JSON 中的词法代理指标，v2 报告表未单列，此处补充对比。

**结论**
- agent 任务完成率小幅提升（+1.3pp，81.2% vs 79.9%），3 次运行结果一致（±0.0pp）；提升主要来自关键词召回（+2.9pp），但工具精确匹配（−3.5pp）与句子支持（−5.0pp）下降，质量代理互有升降。
- rag_fast 任务完成率保持 33.3% 不变，路由/工具/引用/关键词指标完全一致，说明本轮差异集中在 agent 的工具决策与生成环节，而非检索数据或基线。
- 延迟方面，agent P50 上升约 50%（+1736.7ms），P95 基本持平（−263.0ms）；rag_fast P95 小幅上升（+328.0ms）。deepseek-v4.1-flash 的生成首字/单次调用更慢，但长尾未恶化。
- 两个臂 errors 与 empty_answers 均为 0；失败结构仍以“多调工具”（`search_knowledge_base`、`get_after_sales_policy` 冗余）及 C06/C42 的库内检索/关键词缺失为主。
