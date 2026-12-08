"""Agentic RAG 评测 v2：多臂、多次运行、dev/holdout、答案质量代理指标。

与 eval_agent.py 的关系：
- eval_agent.py 保留为单臂 Agent 回归/CI 冒烟；
- 本脚本复用它的数据集加载与 evaluate_case，增加：
  - 基线：rag_fast（纯 RAG，不调用业务工具）
  - 消融：agent_bm25、agent_no_rerank
  - 多次运行 mean ± std
  - dev/holdout 分开报告
  - 引用精度/覆盖率、句子支持度、关键词召回、答案相关性（均为词法代理，非 LLM judge）

用法（backend/ 下）：
    # Lite 冒烟
    python scripts/eval_suite.py --arms agent,rag_fast --runs 1 --limit 6

    # 全量真实 LLM 多臂 × 3 次
    python scripts/eval_suite.py --arms all --runs 3 --split all

产物：
    docs/10-Agent评测报告-v2.md
    docs/agent_eval_v2.json
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import platform
import re
import statistics
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.services import embeddings, reranker  # noqa: E402
from app.services.agent.prompts import AGENT_SYSTEM_PROMPT  # noqa: E402
from app.services.agent.runner import run_agent_stream  # noqa: E402
from app.services.bm25_index import rebuild_from_db  # noqa: E402
from app.services.llm import get_llm  # noqa: E402
from app.services.rag.fallback import FALLBACK_TEXT, GENERAL_SYSTEM_PROMPT  # noqa: E402
from app.services.rag.generation import SYSTEM_PROMPT as RAG_SYSTEM_PROMPT  # noqa: E402
from app.services.rag.generation import make_messages  # noqa: E402
from app.services.rag.retrieval import hybrid_search, is_relevant, rerank_top  # noqa: E402
from app.services.rag.rewrite import rewrite_query  # noqa: E402
from eval_agent import (  # noqa: E402
    ROUTE_LABEL,
    dataset_version,
    evaluate_case,
    is_refusal,
    load_cases,
    pct,
)

ARM_CONFIGS: dict[str, dict[str, Any] | None] = {
    "agent": {},
    "rag_fast": None,
    "agent_bm25": {
        "retrieval_mode": "bm25",
        "embedding_provider": "none",
        "rerank_provider": "none",
    },
    "agent_no_rerank": {"rerank_provider": "none"},
}
DEFAULT_ARMS = "agent"
ALL_ARMS = ",".join(ARM_CONFIGS)


def case_split(case: dict) -> str:
    """确定性 80/20 划分：同一 ID 永远落在同一 split。"""
    digest = int(hashlib.sha256(case["id"].encode("utf-8")).hexdigest(), 16)
    return "holdout" if digest % 5 == 0 else "dev"


@contextmanager
def override_settings(**updates: Any) -> Iterator[None]:
    """临时覆盖运行时配置，结束后恢复（用于消融臂）。"""
    settings = get_settings()
    previous = {key: getattr(settings, key) for key in updates}
    try:
        for key, value in updates.items():
            setattr(settings, key, value)
        yield
    finally:
        for key, value in previous.items():
            setattr(settings, key, value)


async def run_agent_arm(case: dict) -> list[dict]:
    return [
        event
        async for event in run_agent_stream(
            case["query"], case.get("history"), user_id=1
        )
    ]


async def run_rag_fast(case: dict) -> list[dict]:
    """纯 RAG 基线：改写 → 混合检索 → rerank → 生成；不调用业务工具。"""
    started = time.perf_counter()
    try:
        rewritten = await rewrite_query(case["query"], case.get("history"))
        candidates = await asyncio.to_thread(hybrid_search, rewritten)
        top = await asyncio.to_thread(rerank_top, rewritten, candidates)
        relevant = is_relevant(top)
        contexts = top if relevant else []
        if not relevant:
            answer = FALLBACK_TEXT
            status = "fallback"
        else:
            response = await get_llm(streaming=False).ainvoke(
                make_messages(rewritten, contexts)
            )
            answer = response.content if isinstance(response.content, str) else str(response.content)
            status = "ok"
        events = [
            {
                "event": "done",
                "data": {
                    "route": "kb_simple",
                    "status": status,
                    "answer": answer,
                    "contexts": contexts,
                    "steps": 0,
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                    "usage": {},
                },
            }
        ]
    except Exception as exc:  # noqa: BLE001 —— 基线失败也要落一条可统计结果
        events = [
            {
                "event": "done",
                "data": {
                    "route": "kb_simple",
                    "status": "error",
                    "answer": "",
                    "contexts": [],
                    "steps": 0,
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                    "error": str(exc)[:200],
                    "usage": {},
                },
            }
        ]
    return events


async def run_arm(arm: str, case: dict) -> list[dict]:
    if arm == "rag_fast":
        return await run_rag_fast(case)
    with override_settings(**(ARM_CONFIGS[arm] or {})):
        return await run_agent_arm(case)


def _tokens(text: str) -> set[str]:
    import jieba

    return {t.strip() for t in jieba.lcut(text or "") if len(t.strip()) >= 2}


def _sentences(answer: str) -> list[str]:
    # 引用标记 [n] 紧跟在句号后时不要拆成新句子
    parts = re.split(r"(?<=[。！？!?])\s*(?!\[)|\n+", answer or "")
    return [p.strip() for p in parts if p.strip()]


def _cited_numbers(answer: str) -> set[int]:
    numbers: set[int] = set()
    for match in re.finditer(r"\[(\d+(?:\s*[,，]\s*\d+)*)\]", answer or ""):
        for part in re.split(r"[,，]", match.group(1)):
            if part.strip().isdigit():
                numbers.add(int(part.strip()))
    return numbers


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?%?", text or ""))


def evaluate_quality(case: dict, answer: str, contexts: list[dict]) -> dict:
    """词法代理质量指标；不调用 LLM judge。

    - citation_precision: 引用编号在 contexts 范围内的比例
    - citation_coverage: 含有效引用的句子比例
    - sentence_support: 句子与其引用块有至少 2 个词或数字重合的比例
    - keyword_recall: 期望关键词命中率
    - answer_relevance: 问题词与答案词的重合率
    """
    applicable = bool(
        answer
        and not case.get("refusal")
        and case.get("type") != "chitchat"
        and not is_refusal(answer)
    )
    keywords = [k for k in case.get("keywords", []) if k]
    keyword_hits = sum(1 for k in keywords if k in (answer or ""))
    keyword_recall = keyword_hits / len(keywords) if keywords else None

    query_tokens = _tokens(case.get("query", ""))
    answer_tokens = _tokens(answer)
    relevance = (
        len(query_tokens & answer_tokens) / len(query_tokens) if query_tokens else None
    )

    cited = _cited_numbers(answer)
    valid = {n for n in cited if 1 <= n <= len(contexts)}
    citation_precision = len(valid) / len(cited) if cited else 0.0

    sentences = _sentences(answer)
    cited_sentences = 0
    supported_sentences = 0
    for sentence in sentences:
        numbers = _cited_numbers(sentence)
        if not numbers:
            continue
        cited_sentences += 1
        sentence_tokens = _tokens(sentence)
        sentence_numbers = _numbers(sentence)
        supported = False
        for n in numbers:
            if not (1 <= n <= len(contexts)):
                continue
            context = contexts[n - 1]
            context_text = context.get("text", "") if isinstance(context, dict) else str(context)
            if len(sentence_tokens & _tokens(context_text)) >= 2 or (
                sentence_numbers & _numbers(context_text)
            ):
                supported = True
                break
        supported_sentences += int(supported)

    denominator = len(sentences) or 1
    return {
        "applicable": applicable,
        "citation_precision": citation_precision if applicable else None,
        "citation_coverage": cited_sentences / denominator if applicable else None,
        "sentence_support": supported_sentences / denominator if applicable else None,
        "keyword_recall": keyword_recall,
        "answer_relevance": relevance,
    }


def percentile(values: list[int | float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * p))))
    return float(ordered[index])


def _mean(values: list[float | int | None]) -> float | None:
    usable = [float(v) for v in values if v is not None]
    return sum(usable) / len(usable) if usable else None


def summarize_results(results: list[dict]) -> dict:
    """单次运行的指标汇总。"""
    n = len(results)
    quality = [r for r in results if r["quality"]["applicable"]]
    refusal_cases = [r for r in results if r.get("refusal_expected")]
    latencies = [r["latency_ms"] for r in results]
    return {
        "cases": n,
        "route_accuracy": sum(r["route_ok"] for r in results) / n if n else 0.0,
        "tool_accuracy": sum(r["tools_ok"] for r in results) / n if n else 0.0,
        "task_completion": sum(r["completion"] for r in results) / n if n else 0.0,
        "refusal_accuracy": (
            sum(r["refusal_ok"] for r in refusal_cases) / len(refusal_cases)
            if refusal_cases
            else None
        ),
        "citation_precision": _mean([r["quality"]["citation_precision"] for r in quality]),
        "citation_coverage": _mean([r["quality"]["citation_coverage"] for r in quality]),
        "sentence_support": _mean([r["quality"]["sentence_support"] for r in quality]),
        "keyword_recall": _mean([r["quality"]["keyword_recall"] for r in results]),
        "answer_relevance": _mean([r["quality"]["answer_relevance"] for r in results]),
        "avg_steps": _mean([r["steps"] for r in results]) or 0.0,
        "p50_latency_ms": percentile(latencies, 0.50),
        "p95_latency_ms": percentile(latencies, 0.95),
        "quality_cases": len(quality),
        "errors": sum(1 for r in results if r.get("status") == "error"),
        "empty_answers": sum(1 for r in results if not (r.get("answer") or "").strip()),
    }


def summarize_runs(run_metrics: list[dict]) -> dict:
    """多次运行的 mean / std / values。"""
    keys = [
        "route_accuracy", "tool_accuracy", "task_completion", "refusal_accuracy",
        "citation_precision", "citation_coverage", "sentence_support",
        "keyword_recall", "answer_relevance", "avg_steps",
        "p50_latency_ms", "p95_latency_ms", "errors", "empty_answers",
    ]
    summary: dict[str, Any] = {}
    for key in keys:
        values = [m.get(key) for m in run_metrics if m.get(key) is not None]
        if not values:
            summary[key] = {"mean": None, "std": None, "values": []}
            continue
        summary[key] = {
            "mean": statistics.mean(values),
            "std": statistics.pstdev(values) if len(values) > 1 else 0.0,
            "values": values,
        }
    summary["runs"] = len(run_metrics)
    return summary


async def run_once(arm: str, cases: list[dict]) -> list[dict]:
    results: list[dict] = []
    for case in cases:
        events = await run_arm(arm, case)
        result = evaluate_case(case, events)
        done = next((e["data"] for e in reversed(events) if e["event"] == "done"), {})
        contexts = done.get("contexts") or []
        result["arm"] = arm
        result["split"] = case_split(case)
        result["refusal_expected"] = bool(case.get("refusal"))
        result["contexts"] = [
            {"n": i, "doc_name": (c.get("meta") or {}).get("doc_name"), "text": (c.get("text") or "")[:300]}
            for i, c in enumerate(contexts, start=1)
        ]
        result["quality"] = evaluate_quality(case, result.get("answer", ""), contexts)
        result["token_usage"] = done.get("usage") or {}
        result["error"] = done.get("error")
        results.append(result)
        mark = "OK " if result["completion"] else "FAIL"
        print(
            f"[{mark}] {arm:15s} {result['id']} route={result['route']} "
            f"tools={result['tools_used']} {result['latency_ms']}ms",
            flush=True,
        )
    return results


def _fmt(metric: dict | None, percent: bool = False) -> str:
    if not metric or metric.get("mean") is None:
        return "-"
    mean = metric["mean"]
    std = metric.get("std") or 0.0
    if percent:
        return f"{pct(mean)} ± {std * 100:.1f}pp"
    return f"{mean:.1f} ± {std:.1f}"


def render_report(payload: dict) -> str:
    meta = payload["meta"]
    lines = [
        "# Agentic RAG 评测报告 v2（多臂 / 多次 / 质量代理）",
        "",
        f"- 生成时间：{meta['generated_at']}",
        f"- 模型：`{meta['model']}`（mock={meta['mock_llm']}）",
        f"- 检索：`{meta['retrieval_mode']}` / embedding=`{meta['embedding_provider']}` / rerank=`{meta['rerank_provider']}`",
        f"- 数据集：`{meta['dataset_version']}`，{meta['cases']} 条，runs={meta['runs']}，split={meta['split']}",
        f"- 本次 arms：{', '.join(meta['arms'])}",
        "- 质量指标说明：引用精度/覆盖率、句子支持度、关键词召回、答案相关性均为**词法代理**，不是 LLM-as-judge；chitchat/拒答不计入质量均值。",
        "",
        "## 1. 多臂结果",
        "",
        "| Arm | Split | 任务完成 | 路由 | 工具 | 引用精度 | 句子支持 | 关键词召回 | 步数 | P50 / P95 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for arm, data in payload["arms"].items():
        for split, summary in data["summary"].items():
            lines.append(
                f"| {arm} | {split} | {_fmt(summary.get('task_completion'), percent=True)} "
                f"| {_fmt(summary.get('route_accuracy'), percent=True)} | {_fmt(summary.get('tool_accuracy'), percent=True)} "
                f"| {_fmt(summary.get('citation_precision'), percent=True)} | {_fmt(summary.get('sentence_support'), percent=True)} "
                f"| {_fmt(summary.get('keyword_recall'), percent=True)} | {_fmt(summary.get('avg_steps'))} "
                f"| {_fmt(summary.get('p50_latency_ms'))} / {_fmt(summary.get('p95_latency_ms'))} |"
            )

    for arm, data in payload["arms"].items():
        summary_all = data["summary"]["all"]
        lines.append(
            f"- {arm}：errors={int(summary_all.get('errors', {}).get('mean') or 0)}，"
            f"empty_answers={int(summary_all.get('empty_answers', {}).get('mean') or 0)}"
        )

    lines += ["", "## 2. Agent vs 纯 RAG 基线", ""]
    if "agent" in payload["arms"] and "rag_fast" in payload["arms"]:
        agent = payload["arms"]["agent"]["summary"]["all"]
        rag = payload["arms"]["rag_fast"]["summary"]["all"]
        for key, label in [
            ("task_completion", "任务完成率"),
            ("p95_latency_ms", "P95 延迟 (ms)"),
            ("avg_steps", "平均工具步数"),
        ]:
            a = agent.get(key, {}).get("mean")
            r = rag.get(key, {}).get("mean")
            if a is not None and r is not None:
                lines.append(f"- {label}：Agent `{a:.3f}` vs 纯 RAG `{r:.3f}`（差值 `{a - r:+.3f}`）")
    else:
        lines.append("- 本次未同时运行 `agent` 与 `rag_fast`，无基线差值。")

    lines += ["", "## 3. 失败案例（agent / all / 最后一次运行）", ""]
    agent_runs = payload["arms"].get("agent", {}).get("runs", [])
    if agent_runs:
        failures = [r for r in agent_runs[-1]["results"] if not r["completion"]]
        if not failures:
            lines.append("无。")
        else:
            lines += ["| ID | 问题 | 期望路由 | 实际路由 | 期望工具 | 实际工具 | 原因 |", "| --- | --- | --- | --- | --- | --- | --- |"]
            for r in failures:
                reasons = []
                if not r["route_ok"]:
                    reasons.append("路由")
                if r["missing_tools"]:
                    reasons.append("漏调")
                if r["unexpected_tools"]:
                    reasons.append("多调")
                if not r["keyword_ok"]:
                    reasons.append("关键词")
                if not r["refusal_ok"]:
                    reasons.append("拒答")
                if not r["forbidden_ok"]:
                    reasons.append("禁用词")
                lines.append(
                    f"| {r['id']} | {r['query'][:24]} | {ROUTE_LABEL.get(r['expected_route'], r['expected_route'])} "
                    f"| {ROUTE_LABEL.get(r['route'], r['route'])} | {','.join(r['expected_tools']) or '-'} "
                    f"| {','.join(t for t in r['tools_used'] if t) or '-'} | {'/'.join(reasons)} |"
                )
    else:
        lines.append("- 本次未运行 agent 臂。")

    lines += [
        "",
        "## 4. 复现命令",
        "",
        "```bash",
        "# Lite 冒烟（无 Key）",
        "cd backend && python scripts/eval_suite.py --arms agent,rag_fast --runs 1 --limit 6",
        "",
        "# 全量真实 LLM：多臂 × 3 次",
        "cd backend && python scripts/eval_suite.py --arms all --runs 3 --split all",
        "```",
        "",
        "> dev/holdout 按 case id 的 sha256 固定划分；holdout 不参与日常调参。",
        "",
    ]
    return "\n".join(lines)


def _git(*args: str) -> str:
    """读取 git 信息；非 git 环境/命令失败时返回空串。"""
    try:
        return subprocess.check_output(
            ["git", *args],
            cwd=ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).strip()
    except Exception:  # noqa: BLE001
        return ""


def build_manifest(settings, cases: list[dict], args) -> dict:
    """评测 manifest：代码、提示词、数据与关键配置，保证可复现。"""
    prompts = {
        "agent": AGENT_SYSTEM_PROMPT,
        "rag": RAG_SYSTEM_PROMPT,
        "general": GENERAL_SYSTEM_PROMPT,
    }
    prompt_hashes = {
        name: hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
        for name, text in prompts.items()
    }
    return {
        "git_sha": _git("rev-parse", "HEAD"),
        "git_dirty": bool(_git("status", "--porcelain")),
        "python": platform.python_version(),
        "prompt_hash": hashlib.sha256(
            "\n---\n".join(prompts.values()).encode("utf-8")
        ).hexdigest()[:16],
        "prompt_hashes": prompt_hashes,
        "config": {
            "llm_model": settings.llm_model,
            "llm_rewrite_model": settings.llm_rewrite_model or settings.llm_model,
            "retrieval_mode": settings.retrieval_mode,
            "embedding_provider": settings.embedding_provider,
            "rerank_provider": settings.rerank_provider,
            "agent_max_steps": settings.agent_max_steps,
            "agent_tool_timeout_s": settings.agent_tool_timeout_s,
            "history_max_chars": getattr(settings, "history_max_chars", None),
            "mock_llm": settings.mock_llm,
        },
        "dataset_version": dataset_version(cases),
        "cases": [c["id"] for c in cases],
        "args": {
            "arms": args.arms,
            "runs": args.runs,
            "split": args.split,
            "limit": args.limit,
            "types": args.types,
        },
    }


def _metric_mean(metric) -> float | None:
    """summary 中是 {mean,std,values}；兼容已经是标量的情况。"""
    if isinstance(metric, dict):
        return metric.get("mean")
    return metric


def enforce_gate(metrics: dict, args) -> None:
    """按阈值检查主臂指标；不满足时退出码 1。"""
    checks: list[tuple[str, float | None, float]] = []
    if args.fail_under_route is not None:
        checks.append(("route_accuracy", _metric_mean(metrics.get("route_accuracy")), args.fail_under_route))
    if args.fail_under_tools is not None:
        checks.append(("tool_accuracy", _metric_mean(metrics.get("tool_accuracy")), args.fail_under_tools))
    if args.fail_under_refusal is not None:
        checks.append(("refusal_accuracy", _metric_mean(metrics.get("refusal_accuracy")), args.fail_under_refusal))
    if args.fail_under_task is not None:
        checks.append(("task_completion", _metric_mean(metrics.get("task_completion")), args.fail_under_task))

    failed = False
    for name, value, threshold in checks:
        passed = value is not None and value >= threshold
        print(
            f"[eval-gate] {name}={value:.4f} (>= {threshold:.4f}) {'OK' if passed else 'FAIL'}",
            flush=True,
        )
        failed = failed or not passed

    if args.max_errors is not None:
        value = _metric_mean(metrics.get("errors")) or 0.0
        passed = value <= args.max_errors
        print(f"[eval-gate] errors={value:.0f} (<= {args.max_errors}) {'OK' if passed else 'FAIL'}", flush=True)
        failed = failed or not passed
    if args.max_empty is not None:
        value = _metric_mean(metrics.get("empty_answers")) or 0.0
        passed = value <= args.max_empty
        print(f"[eval-gate] empty_answers={value:.0f} (<= {args.max_empty}) {'OK' if passed else 'FAIL'}", flush=True)
        failed = failed or not passed

    if failed:
        raise SystemExit("[eval-gate] 质量门禁未通过")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arms", default=DEFAULT_ARMS, help=f"逗号分隔或 all：{ALL_ARMS}")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--split", choices=["all", "dev", "holdout"], default="all")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--types", default=None)
    parser.add_argument("--out", default=str(ROOT / "docs" / "10-Agent评测报告-v2.md"))
    parser.add_argument("--json-out", default=str(ROOT / "docs" / "agent_eval_v2.json"))
    parser.add_argument("--gate-arm", default="agent", help="用于质量门禁的臂")
    parser.add_argument("--fail-under-route", type=float, default=None)
    parser.add_argument("--fail-under-tools", type=float, default=None)
    parser.add_argument("--fail-under-refusal", type=float, default=None)
    parser.add_argument("--fail-under-task", type=float, default=None)
    parser.add_argument("--max-errors", type=int, default=None)
    parser.add_argument("--max-empty", type=int, default=None)
    args = parser.parse_args()

    arm_names = list(ARM_CONFIGS) if args.arms.strip() == "all" else [
        a.strip() for a in args.arms.split(",") if a.strip()
    ]
    unknown = [a for a in arm_names if a not in ARM_CONFIGS]
    if unknown:
        raise SystemExit(f"unknown arms: {unknown}; available: {list(ARM_CONFIGS)}")
    if not 1 <= args.runs <= 10:
        raise SystemExit("--runs must be 1..10")

    types = set(args.types.split(",")) if args.types else None
    cases = load_cases(None, types)
    if args.split != "all":
        cases = [c for c in cases if case_split(c) == args.split]
    if args.limit:
        cases = cases[: args.limit]
    if not cases:
        raise SystemExit("no cases selected")

    settings = get_settings()
    bm25_size = await rebuild_from_db()
    print(f"[eval] bm25 size={bm25_size}", flush=True)
    if settings.vector_enabled:
        await asyncio.to_thread(embeddings.get_embedding_model)
        if settings.rerank_provider == "local":
            await asyncio.to_thread(reranker.get_reranker)
    else:
        print("[Lite] skip embedding/reranker preheat", flush=True)

    meta = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "manifest": build_manifest(settings, cases, args),
        "model": settings.llm_model,
        "mock_llm": settings.mock_llm,
        "retrieval_mode": settings.retrieval_mode,
        "embedding_provider": settings.embedding_provider,
        "rerank_provider": settings.rerank_provider,
        "dataset_version": dataset_version(cases),
        "cases": len(cases),
        "runs": args.runs,
        "split": args.split,
        "arms": arm_names,
    }

    payload: dict[str, Any] = {"meta": meta, "arms": {}}
    started = time.perf_counter()
    for arm in arm_names:
        run_metrics: list[dict] = []
        run_payloads: list[dict] = []
        for run_idx in range(1, args.runs + 1):
            print(f"\n=== {arm} run {run_idx}/{args.runs} ===", flush=True)
            results = await run_once(arm, cases)
            metrics = {
                "all": summarize_results(results),
                "dev": summarize_results([r for r in results if r["split"] == "dev"]),
                "holdout": summarize_results([r for r in results if r["split"] == "holdout"]),
            }
            run_metrics.append(metrics["all"])
            run_payloads.append({"run": run_idx, "metrics": metrics, "results": results})
        payload["arms"][arm] = {
            "summary": {
                "all": summarize_runs([r["metrics"]["all"] for r in run_payloads]),
                "dev": summarize_runs([r["metrics"]["dev"] for r in run_payloads]),
                "holdout": summarize_runs([r["metrics"]["holdout"] for r in run_payloads]),
            },
            "runs": run_payloads,
        }

    payload["meta"]["elapsed_s"] = round(time.perf_counter() - started, 1)
    report = render_report(payload)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    json_out = Path(args.json_out)
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nreport -> {out}\njson   -> {json_out}", flush=True)

    if args.gate_arm not in payload["arms"]:
        raise SystemExit(f"--gate-arm {args.gate_arm} 不在本次评测臂中：{list(payload['arms'])}")
    enforce_gate(payload["arms"][args.gate_arm]["summary"]["all"], args)


if __name__ == "__main__":
    asyncio.run(main())
