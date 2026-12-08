"""评测 v2 的纯函数回归（Issue #10）。"""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load_module():
    path = ROOT / "backend" / "scripts" / "eval_suite.py"
    spec = importlib.util.spec_from_file_location("eval_suite_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_case_split_is_deterministic_and_80_20():
    module = _load_module()
    cases = [json.loads(line) for line in (ROOT / "sample_data" / "agent_cases.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    splits = {c["id"]: module.case_split(c) for c in cases}
    assert splits == {c["id"]: module.case_split(c) for c in cases}
    holdout = sum(v == "holdout" for v in splits.values())
    assert 5 <= holdout <= 15


def test_quality_proxy_supports_cited_sentence():
    module = _load_module()
    case = {"query": "星河 X5 售价多少", "type": "kb_simple", "keywords": ["3999"]}
    contexts = [{"text": "星河 X5 官方售价 3999 元", "meta": {"doc_name": "商品参数表.csv"}}]
    quality = module.evaluate_quality(case, "星河 X5 官方售价为 3999 元。[1]", contexts)
    assert quality["applicable"] is True
    assert quality["citation_precision"] == 1.0
    assert quality["citation_coverage"] == 1.0
    assert quality["sentence_support"] == 1.0
    assert quality["keyword_recall"] == 1.0


def test_quality_proxy_marks_refusal_not_applicable():
    module = _load_module()
    case = {"query": "库外问题", "type": "refusal", "refusal": True, "keywords": []}
    quality = module.evaluate_quality(case, "抱歉，知识库中未找到相关内容。", [])
    assert quality["applicable"] is False
    assert quality["citation_precision"] is None
    assert quality["sentence_support"] is None


def test_summarize_results_and_arms():
    module = _load_module()
    assert "agent" in module.ARM_CONFIGS
    assert "rag_fast" in module.ARM_CONFIGS
    results = [
        {
            "route_ok": True, "tools_ok": True, "completion": True,
            "refusal_expected": False, "refusal_ok": True,
            "steps": 1, "latency_ms": 100,
            "quality": {"applicable": True, "citation_precision": 1.0,
                        "citation_coverage": 1.0, "sentence_support": 1.0,
                        "keyword_recall": 1.0, "answer_relevance": 1.0},
        },
        {
            "route_ok": False, "tools_ok": False, "completion": False,
            "refusal_expected": True, "refusal_ok": False,
            "steps": 0, "latency_ms": 200,
            "quality": {"applicable": False, "citation_precision": None,
                        "citation_coverage": None, "sentence_support": None,
                        "keyword_recall": None, "answer_relevance": None},
        },
    ]
    summary = module.summarize_results(results)
    assert summary["task_completion"] == 0.5
    assert summary["citation_precision"] == 1.0
    assert summary["p95_latency_ms"] == 200


def _gate_args(**overrides):
    base = dict(
        fail_under_route=None,
        fail_under_tools=None,
        fail_under_refusal=None,
        fail_under_task=None,
        max_errors=None,
        max_empty=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_eval_gate_passes_and_fails():
    module = _load_module()
    metrics = {
        "route_accuracy": {"mean": 0.96, "std": 0.0},
        "tool_accuracy": {"mean": 0.88, "std": 0.0},
        "refusal_accuracy": {"mean": 1.0, "std": 0.0},
        "task_completion": {"mean": 0.8, "std": 0.0},
        "errors": {"mean": 0.0, "std": 0.0},
        "empty_answers": {"mean": 0.0, "std": 0.0},
    }
    module.enforce_gate(
        metrics,
        _gate_args(
            fail_under_route=0.95,
            fail_under_tools=0.80,
            fail_under_refusal=0.95,
            max_errors=0,
            max_empty=0,
        ),
    )
    with pytest.raises(SystemExit):
        module.enforce_gate(metrics, _gate_args(fail_under_route=0.99))


def test_manifest_contains_code_prompt_and_config():
    module = _load_module()
    settings = SimpleNamespace(
        llm_model="test-model",
        llm_rewrite_model="",
        retrieval_mode="bm25",
        embedding_provider="none",
        rerank_provider="none",
        agent_max_steps=3,
        agent_tool_timeout_s=8,
        history_max_chars=6000,
        mock_llm=True,
    )
    args = SimpleNamespace(arms="agent", runs=1, split="all", limit=None, types=None)
    manifest = module.build_manifest(settings, [{"id": "C01"}], args)
    assert manifest["prompt_hash"]
    assert set(manifest["prompt_hashes"]) == {"agent", "rag", "general"}
    assert manifest["config"]["llm_model"] == "test-model"
    assert "git_sha" in manifest
