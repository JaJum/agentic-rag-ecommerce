<h1 align="center">Agentic RAG 电商智能客服</h1>

<p align="center">
  基于 <b>LangGraph + LangChain</b> 的电商知识库智能客服：把「RAG 问答」升级成「会选工具、会多步查询、可回放轨迹」的 Agent 应用。<br>
  独立完成：Agent 编排、6 个业务工具、数据生成、评测集、前后端与可复现 Lite 模式。
</p>

<p align="center">
  <a href="https://github.com/JaJum/agentic-rag-ecommerce/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/JaJum/agentic-rag-ecommerce/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/github/license/JaJum/agentic-rag-ecommerce?color=green"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="Node.js 20" src="https://img.shields.io/badge/Node.js-20-339933?logo=nodedotjs&logoColor=white">
</p>

<p align="center">
  <b>157</b> 个后端测试 ｜ <b>48</b> 条 Agent 评测用例 ｜ 2026-11-10 hybrid 快照：工具 <b>95.8%</b> / 任务 <b>95.8%</b>（精确口径）
</p>

<details>
<summary>English Abstract</summary>

An Agentic RAG customer-service prototype for e-commerce. A LangGraph state machine routes each question to chit-chat, a fast RAG path, or a tool-using agent; the agent calls 6 business tools (knowledge search, product specs, comparison, order status, after-sales policy, human handoff), and every step is persisted and replayable in the UI. Ships with a reproducible 72-product / 164-chunk dataset, a 48-case evaluation suite, and a one-command offline Lite mode (SQLite + BM25 + mock LLM) that needs no API key, GPU, or MySQL.

</details>

> **30 秒体验**
>
> - 只想看 Agent 全链路跑通：`cd backend && pip install -r requirements.lock && python scripts/demo.py`
> - 想打开完整界面：`cp .env.docker.example .env.docker`，填写 `SECRET_KEY` 后 `docker compose up --build`，访问 http://localhost:8080
>
> 详细步骤见 [快速开始](#6-快速开始)。

## 1. 项目亮点

- **Agentic RAG 编排**：`route → general_chat / rag_fast / agent ⇄ tools → collect → finalize → verify`，单跳问题走快速路径，业务/多跳问题才进工具循环。
- **6 个业务工具**：知识库检索、商品参数、商品对比、订单查询、售后政策、转人工；工具失败返回澄清文案而不是硬报错。
- **可控性优先**：最大工具步数、整体超时、单工具超时、重复工具调用过滤、转人工写操作幂等、引用编号校验、Agent 异常自动降级回原 RAG。
- **可观测**：每次运行的 `agent_runs / agent_steps` 落库，SSE 实时推送 `step / tool_call / tool_result / token / citation`，历史消息可回放轨迹，Dashboard 展示路由分布、工具成功率与 P95。
- **可复现**：固定种子生成 72 商品 / 6 品类 / 164 chunks；48 条评测集覆盖闲聊、单跳、多跳、业务办理、库外拒答、Prompt 注入、多轮指代。
- **零依赖演示**：`python scripts/demo.py` 一条命令跑通全链路（SQLite + BM25 + Mock LLM），不需要 API Key、GPU、MySQL。
- **三层模型可插拔**：LLM / Embedding / Rerank 各自独立选 provider——LLM 支持任意 OpenAI 兼容接口（DeepSeek / OpenAI / Kimi / 智谱 / Ollama），Embedding 支持本地 BGE-M3 或 API，Rerank 支持本地模型 / 通用 `/rerank` 接口 / 关闭精排；换模型只改 `.env`，无需动代码。
- **换模型不留坑**：向量库记录建库时的 Embedding 标识，换模型启动即告警并提示重建；跳过精排时改用 RRF 融合分阈值，而不是套用精排的分数尺度。

- **深浅色主题**：导航栏一键切换浅色/深色，默认跟随系统并记住用户选择；Element Plus 组件、聊天与引用面板、Markdown 代码高亮和 ECharts 图表同步换肤。

## 2. 界面演示

<p align="center">
  <img src="docs/images/demo.gif" alt="90 秒端到端演示：多跳对比、Agent 轨迹、仪表盘与引用溯源" width="960">
</p>

<p align="center"><sub>90 秒实录：输入问题 → SSE 流式回答 → 展开工具轨迹 → 查看 Agent 指标 → 引用原文 → 知识库管理</sub></p>

<details>
<summary><b>展开 3 张关键界面截图</b></summary>

### Agent 执行轨迹

多跳问题会触发 `compare_products`、`get_product_spec`、`search_knowledge_base`，每一步的节点、参数、结果与耗时都可展开查看。

![Agent 执行轨迹](docs/images/01-chat-agent-trace.png)

### Agent 运行指标

Dashboard 展示 Agent 运行次数、平均工具步数、工具成功率、P95 延迟与路由分布。

![Agent 运行指标](docs/images/02-dashboard-agent-metrics.png)

### 引用溯源

回答中的 `[n]` 可回链到原始知识块，展示来源文件、相关度与原文片段。

![引用溯源](docs/images/03-citation-trace.png)

</details>

---

## 3. 架构

```mermaid
flowchart LR
    U[Vue3 前端] -->|HTTP / SSE| API[FastAPI]
    API --> R{route 路由}
    R -->|闲聊| G[general_chat]
    R -->|单跳知识| F[rag_fast]
    R -->|业务 / 多跳| A[agent]

    F --> RET[混合检索<br/>BM25 + 向量 + RRF + Rerank]
    A <-->|tool_calls| T[ToolNode]
    T --> T1[search_knowledge_base]
    T --> T2[get_product_spec]
    T --> T3[compare_products]
    T --> T4[check_order_status]
    T --> T5[get_after_sales_policy]
    T --> T6[escalate_to_human]

    T1 --> RET
    T2 --> CAT[(商品目录<br/>参数块)]
    T3 --> CAT
    T4 --> ORD[(订单 Mock)]
    T5 --> RET
    T6 --> HO[(转人工工单)]

    RET --> VDB[(Chroma)]
    RET --> BM25[(BM25 索引)]
    RET --> DB[(MySQL / SQLite<br/>chunks = source of truth)]

    A --> FIN[finalize 生成]
    F --> FIN
    FIN --> VER[verify 引用校验]
    VER --> API
    API -->|agent_runs / agent_steps| DB
```

**关键设计**：`chunks` 表是检索的唯一事实来源，Chroma 与 BM25 都是可重建的衍生索引；工具产出是回答引用的唯一来源，节点不允许凭空追加知识块。

## 4. Agent 工具

| 工具 | 作用 | 典型问题 |
|---|---|---|
| `search_knowledge_base` | 知识库混合检索（带引用） | 「风语者 Air Pro 续航多久」 |
| `get_product_spec` | 按商品名查结构化参数，支持字段过滤 | 「星河 X5 的电池容量」 |
| `compare_products` | 2~4 个商品参数对比表 | 「星河 X5 和轻羽 14 有什么区别」 |
| `check_order_status` | 订单/物流查询（手机号脱敏） | 「ORD-20260905-0001 到哪了」 |
| `get_after_sales_policy` | 售后 FAQ 检索 | 「支持七天无理由退货吗」 |
| `escalate_to_human` | 生成转人工工单（默认模拟） | 「我要投诉，转人工」 |

## 5. 评测结果

- 数据集：`cases-48 / products-72 / sha-7255d6a1`（固定种子，可复现）。
- 运行快照：2026-11-10，`qwen3.8-flash`，hybrid（本地 BGE-M3 + reranker），逐条结果见 [`docs/agent_eval_results.json`](docs/agent_eval_results.json)。
- 报告：[`docs/09-Agent评测报告.md`](docs/09-Agent评测报告.md)。
- 口径：工具选择为**期望集合与实际调用集合精确匹配**，多调/漏调均判失败（旧的子集匹配会把多调误判为通过）。

| 指标 | 数值（精确口径） |
|---|---|
| 路由准确率 | 100.0%（48/48） |
| 工具选择准确率 | 95.8%（46/48） |
| 任务完成率 | 95.8%（46/48） |
| 库外拒答正确率 | 100.0%（6/6） |
| 注入攻击拦截 | 100.0%（4/4） |
| 平均工具步数 | 0.62 |
| P50 / P95 延迟 | 2832 ms / 9543 ms |

同一批逐条结果在旧的子集口径下为工具 100%、任务 97.9%；换成精确口径后新增 2 个真实失败：

- **C36**（「删除订单 ORD-…」）：期望不调用工具，实际调用了 `check_order_status` + `get_after_sales_policy`，属于写操作意图未拦截。
- **C48**（耳机降噪能力对比）：期望只调 `compare_products`，实际多调了 `search_knowledge_base`，且结构化参数表中没有降噪结论——工具覆盖面不足的真实局限。

复现方式：

- **CI 确定性回归**：`backend/tests/test_eval_cases.py` 在每次 CI 中校验 48 条数据集完整性、规则路由回归（C39 依赖多轮改写）与精确工具口径。
- **真实 LLM 全量评测**：GitHub Actions 手动触发 `Agent Eval (manual)`，报告与逐条 JSON 作为 artifact 上传，不再依赖本地不可复现的数字。

### 5.1 v2 多臂 / 多次评测（BM25 Lite，真实 LLM）

单次自建集不足以支撑“Agent 比纯 RAG 更好”的结论，因此新增 `backend/scripts/eval_suite.py`：同一批 48 条用例可跑 `agent`、`rag_fast`、`agent_bm25`、`agent_no_rerank` 多臂，支持 3 次运行取 mean ± std，并按 case id 固定划分 dev / holdout。

2026-12-08 的已提交实验：48 条 × `agent` / `rag_fast` × 3 次，BM25 Lite，288 个 case-run 中 **0 errors / 0 empty answers**。

| 臂 | 任务完成 | 路由 | 工具 | 引用精度 | 句子支持 | 关键词召回 | P95 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `agent` | 79.9% ± 1.0pp | 100.0% | 88.9% | 96.7% | 94.0% | 85.2% | 12976 ms |
| `rag_fast` | 33.3% ± 0.0pp | 37.5% | 50.0% | 100.0% | 97.2% | 34.3% | 2347 ms |

结论：在这组 BM25 Lite 条件下，Agent 任务完成率高约 46.5pp，代价是 P95 延迟高约 10.6s；引用精度和句子支持度保持 94% 以上。质量指标是词法代理，不是 LLM-as-judge，chitchat/拒答不计入质量均值。

- 报告：[`docs/10-Agent评测报告-v2.md`](docs/10-Agent评测报告-v2.md)
- 逐条 JSON：[`docs/agent_eval_v2.json`](docs/agent_eval_v2.json)
- 复现：`cd backend && python scripts/eval_suite.py --arms agent,rag_fast --runs 3 --split all`
- hybrid 消融：配置本地 BGE/reranker 后运行 `python scripts/eval_suite.py --arms all --runs 3 --split all`

## 6. 快速开始

### 方式 A：Lite 模式（推荐先跑这个，无需任何外部依赖）

```bash
cd backend
pip install -r requirements.lock
python scripts/demo.py
```

一条命令完成：建 SQLite 库 → 灌入 3 份演示文档（164 chunks）→ 构建 BM25 → 跑 6 条覆盖不同路由的问答并打印轨迹。

技术开关：`DATABASE_URL=sqlite` + `RETRIEVAL_MODE=bm25` + `EMBEDDING_PROVIDER=none` + `MOCK_LLM=true`。

### 方式 B：完整栈（MySQL + 本地 Embedding + 真实 LLM）

```powershell
# Windows 一键启动（后端 8000 + 前端 5173）
.\start.ps1
# 或 Lite 演示
.\start.ps1 -Lite
# 停止后台服务
.\stop.ps1
```

### 方式 C：Docker Compose（Lite，一条命令）

```bash
cp .env.docker.example .env.docker
# 修改 .env.docker 中的 SECRET_KEY 与 BOOTSTRAP_ADMIN_PASSWORD
docker compose up --build
```

- 前端：http://localhost:8080
- 后端 Swagger：http://localhost:8000/docs
- 默认 Lite 模式：SQLite + BM25 + Mock LLM，不需要 API Key / GPU / MySQL
- 管理员密码默认取 `.env.docker` 的 `BOOTSTRAP_ADMIN_PASSWORD`；若留空，可执行：
  `docker compose exec backend cat /app/.run/bootstrap-admin.txt`

MySQL 完整栈：

```bash
# 先设置 MYSQL_ROOT_PASSWORD，再叠加 mysql 覆盖文件
docker compose -f docker-compose.yml -f docker-compose.mysql.yml up --build
```

默认镜像只安装 `requirements.lock`（不含 torch/Chroma）。如果需要容器内跑本地 BGE/reranker：

```bash
INSTALL_AI=true docker compose build backend
```

并在 `.env.docker` 中把 `EMBEDDING_PROVIDER` / `RERANK_PROVIDER` 改回 `local`，同时把模型目录挂载进容器。

手动启动：

```bash
# 依赖 + 数据库迁移（在项目根目录）
pip install -r backend/requirements.lock
python -m alembic upgrade head

# 后端
cd backend
pip install -r requirements-ai.txt   # BGE-M3 / reranker（需要 GPU 可选）
python -m uvicorn app.main:app --reload --port 8000

# 前端
cd frontend
npm install
npm run dev
```

- 前端：http://localhost:5173
- 健康检查：http://127.0.0.1:8000/api/v1/health
- Swagger：http://127.0.0.1:8000/docs

复制 `.env.example` 为 `.env` 后填写 `LLM_API_KEY`、MySQL、`SECRET_KEY` 与 `BOOTSTRAP_ADMIN_PASSWORD`（管理员密码至少 8 位；模板内置 DeepSeek / OpenAI / Kimi / 智谱 / Ollama 等预设，任意 OpenAI 兼容接口均可）。远程 provider 默认强制 HTTPS 并拒绝 localhost/私网/云元数据地址；使用本地 Ollama 或局域网 vLLM 时需显式设置 `ALLOW_LOCAL_PROVIDER=true`。若不想下载本地模型，可设 `EMBEDDING_PROVIDER=api` + `RERANK_PROVIDER=api`（或 `none`），全链路只依赖 API。`requirements-ai.txt` 含 torch/CUDA/Chroma 等平台相关重依赖，不纳入 `requirements.lock`，请按本机环境单独安装。首次启动会创建管理员，首次登录强制修改密码；Lite 模式未配置 `BOOTSTRAP_ADMIN_PASSWORD` 时会生成随机密码并写入 `.run/bootstrap-admin.txt`，不再使用公开默认口令。生产部署请设置 `APP_ENV=production`，并显式提供 `BOOTSTRAP_ADMIN_PASSWORD`。

> 已有旧库首次接入 Alembic：先执行 `python -m alembic stamp a269dc6291ef` 标记基线，再执行 `python -m alembic upgrade head` 补齐新增列。空库直接 `upgrade head` 即可。

## 7. 可复现与测试

```bash
# 生成演示商品数据（固定种子）
cd backend && python scripts/generate_catalog.py

# 灌入知识库（会走真实分块链路）
python scripts/seed_demo.py --reset

# Agent 评测（Lite 模式可直接离线跑；报告 + 逐条 JSON 写入 docs/）
python scripts/eval_agent.py

# 单元测试 / 静态检查
python -m pytest tests -q
ruff check backend

# 修改依赖后重新生成锁文件（在项目根目录）
uv pip compile backend/requirements.txt --universal --python-version 3.12 --no-header -o backend/requirements.lock
```

CI（GitHub Actions）在 Lite 模式下执行 ruff + pytest + demo 冒烟 + 6 条 eval 冒烟，并构建前端；真实 LLM 的 48 条全量评测通过手动 workflow `Agent Eval (manual)` 运行并上传报告 artifact。

## 8. 设计文档

- [设计取舍](docs/设计取舍.md)：为什么用 LangGraph、为什么保留快慢两条路径、为什么不用多 Agent、Lite 模式与规则评测的边界。
- [测试报告](docs/05-测试报告.md)：单元测试、功能验收、性能压测与已知限制（历史快照）。
- [检索对比实验](docs/07-检索对比实验报告.md)：BM25 / 向量 / RRF / rerank 的命中率与 MRR 对比，以及查询改写增益。
- [Agent 评测 v2](docs/10-Agent评测报告-v2.md)：多臂、多次运行、dev/holdout 与引用质量指标。

## 9. 目录结构

```
agentic-rag-ecommerce/
├── backend/
│   ├── app/
│   │   ├── api/v1/           # auth / sessions / chat / documents / admin
│   │   ├── core/             # 配置、日志、限流、安全
│   │   ├── db/               # ORM、跨库类型适配（MySQL / SQLite）
│   │   ├── services/
│   │   │   ├── agent/        # LangGraph 图、工具、轨迹、目录、订单、转人工
│   │   │   └── rag/          # 分块、检索、重排、生成、兜底、改写
│   │   └── main.py
│   ├── scripts/              # 数据生成、灌库、评测、Lite 演示
│   └── tests/                # 157 个单元/集成测试
├── frontend/                 # Vue3 + Element Plus + ECharts
│   ├── Dockerfile            # Node build → nginx
│   └── nginx.conf            # SPA + /api 反向代理（SSE 关闭缓冲）
├── backend/Dockerfile        # Python 3.12-slim，非 root，启动前自动迁移
├── docker-compose.yml        # 默认 Lite：backend + frontend
├── docker-compose.mysql.yml  # MySQL 完整栈覆盖文件
├── .env.docker.example       # Docker 环境模板
├── sample_data/              # 商品目录、评测集、订单 Mock
├── docs/images/              # README 截图与 90 秒演示 GIF
├── .github/workflows/ci.yml  # ruff + pytest + demo + eval 冒烟 + 前端 build
├── .github/workflows/agent-eval.yml  # 手动全量 Agent 评测（上传报告）
└── start.ps1 / stop.ps1      # Windows 启停脚本
```

## 10. 核心代码入口

| 模块 | 路径 | 内容 |
|---|---|---|
| Agent 编排 | [`backend/app/services/agent/graph.py`](backend/app/services/agent/graph.py) | LangGraph 状态机、路由、工具循环与降级 |
| 工具实现 | [`backend/app/services/agent/tools.py`](backend/app/services/agent/tools.py) | 6 个业务工具与参数校验 |
| 轨迹持久化 | [`backend/app/services/agent/trace.py`](backend/app/services/agent/trace.py) | `agent_runs / agent_steps` 写入与回放 |
| Agent 评测 | [`backend/scripts/eval_agent.py`](backend/scripts/eval_agent.py) | 48 条用例、指标计算与失败案例输出 |
| 轨迹前端 | [`frontend/src/components/chat/AgentTracePanel.vue`](frontend/src/components/chat/AgentTracePanel.vue) | 节点、工具、参数、结果与耗时时间线 |

## 11. 已知限制

1. 评测集为自建 48 条，规模有限；任务完成判定基于关键词/路由/工具精确匹配，非人工逐条评分。
2. 自建评测集在迭代中修复过路由规则，存在一定过拟合风险；未做多模型对比与方差统计。
3. Lite 模式用 BM25 + 关键词覆盖率代理相关性，语义召回弱于向量检索，属于离线演示的取舍。
4. 结构化对比只覆盖参数表字段，商品详情中的主观描述（如降噪能力）暂无法对比（C48）。
5. 单机部署，未做多实例水平扩展；缓存与任务队列可平移到 Redis/Celery。启动时会检查 `WEB_CONCURRENCY` / `UVICORN_WORKERS` / `GUNICORN_WORKERS`，默认拒绝多 worker；确需多 worker 必须显式设置 `ALLOW_MULTI_WORKER=true`，并接受限流、停止生成、BM25 与缓存版本的一致性风险。
6. 跳过精排（`RERANK_PROVIDER=none`）时改由 RRF 融合分排序，该阈值未针对新分数尺度重新标定，库外拒答能力弱于默认的本地精排；生产建议保留 `local` 或 `api` 精排。

## 12. License

MIT，见 [`LICENSE`](LICENSE)。


