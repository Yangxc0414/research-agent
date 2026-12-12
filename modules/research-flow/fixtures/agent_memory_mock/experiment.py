# coding: utf-8
"""Deterministic mock adaptive-retrieval algorithms for workflow validation.

The harness simulates retrieval over synthetic memory records. It does not call
an external API and does not model a production agent-memory system.
"""
import copy
import json
import random
import statistics
import sys
from pathlib import Path

TOP_K = 3
MAX_ROUNDS = 3
MARGIN_THRESHOLD = 0.12
ABSOLUTE_SCORE_THRESHOLD = 0.55
TOKEN_BUDGET = 40
AGENT_OVERHEAD_PER_RECOVERY = 10
FAILURE_COUNT_THRESHOLD = 1
METRICS = ("evidence_recall_at_10", "new_evidence_recall", "recovery_steps", "token_cost",
           "irrelevant_evidence_rate", "unnecessary_recovery_rate", "recoverable_detection_auroc",
           "trigger_true_positive_rate", "trigger_false_positive_rate", "trigger_precision")


def jaccard(left, right):
    a, b = set(left), set(right)
    return len(a & b) / max(1, len(a | b))


def score_memory(query_tokens, memory, rng):
    overlap = jaccard(query_tokens, memory["memory_tokens"])
    modality = 1.0 if memory.get("modality") == "text" else 0.2
    recency = 1.0 / (1.0 + 0.03 * max(0, 20 - int(memory.get("timestamp", 0))))
    plausible = 0.45 if memory.get("plausible_irrelevant") else 0.0
    jitter = rng.uniform(-0.015, 0.015)
    return 0.70 * overlap + 0.10 * modality + 0.05 * recency + plausible + jitter


def retrieve(query_tokens, records, rng, top_k=TOP_K):
    ranked = [(score_memory(query_tokens, memory, rng), memory) for memory in records]
    ranked.sort(key=lambda row: row[0], reverse=True)
    return ranked[:top_k]


def is_evidence(memory):
    return bool(memory.get("is_evidence")) and float(memory.get("utility", 0.0)) >= 0.7


def prepare_group(condition, records, query_id):
    condition = condition.replace("_with_history", "").replace("_no_history", "")
    group = [copy.deepcopy(memory) for memory in records if memory.get("query_id") == query_id]
    evidence = [memory for memory in group if is_evidence(memory)]
    irrelevant = [memory for memory in group if not is_evidence(memory)]
    if condition == "no_evidence":
        return irrelevant[:3]
    if condition in ("already_covered", "post_retrieval_failure"):
        return evidence[:2] + irrelevant[:1]
    if condition == "sparse_evidence":
        return evidence[:2] + irrelevant[:1]
    if condition == "high_margin_irrelevant":
        plausible = copy.deepcopy(irrelevant[0]) if irrelevant else {
            "memory_id": "PLAUSIBLE-%s" % query_id, "query_id": query_id,
            "query_tokens": [], "memory_tokens": [], "modality": "text",
            "timestamp": 1, "utility": 0.69, "is_evidence": False, "split_id": "evaluation"}
        plausible["plausible_irrelevant"] = True
        plausible["memory_tokens"] = query_rewrite(query_id)
        return evidence + [plausible] + irrelevant[1:2]
    return group


def initial_signal(records, query_id, seed):
    rng = random.Random(seed)
    group = prepare_group("recoverable_miss", records, query_id)
    ranked = retrieve(["agent", "memory"], group, rng, TOP_K)
    evidence = [memory for memory in group if is_evidence(memory)]
    initial_seen = {memory["memory_id"] for _, memory in ranked if is_evidence(memory)}
    margin = ranked[0][0] - ranked[1][0] if len(ranked) > 1 else 0.0
    top_score = ranked[0][0] if ranked else 0.0
    return {"recoverable": len(evidence) > len(initial_seen), "margin": margin, "top_score": top_score}


def calibrate_thresholds(records, seed):
    signals = [initial_signal(records, query_id, seed) for query_id in sorted({row["query_id"] for row in records})]
    return {"margin_threshold": max(0.05, statistics.median(row["margin"] for row in signals)),
            "score_threshold": statistics.median(row["top_score"] for row in signals)}


def auroc(rows):
    positive = [row["score"] for row in rows if row["label"]]
    negative = [row["score"] for row in rows if not row["label"]]
    if not positive or not negative:
        return 0.5
    wins = sum(1 if p > n else 0.5 if p == n else 0 for p in positive for n in negative)
    return wins / (len(positive) * len(negative))


def query_rewrite(query_id):
    if query_id.endswith("1"):
        return ["agent", "memory", "retrieval"]
    if query_id.endswith("2"):
        return ["agent", "memory", "planning"]
    if query_id.endswith("3"):
        return ["agent", "memory", "reflection"]
    return ["agent", "memory", "evidence"]


def run_case(method, condition, records, query_id, seed, thresholds):
    rng = random.Random(seed)
    group = prepare_group(condition, records, query_id)
    base_condition = condition.replace("_with_history", "").replace("_no_history", "")
    prior_failures = 2 if condition in ("repeated_failure", "recoverable_miss_with_history", "already_covered_with_history", "no_evidence_with_history") else 0
    evidence = [memory for memory in group if is_evidence(memory)]
    total_evidence = len(evidence)
    original_query = query_rewrite(query_id)
    if base_condition in ("repeated_failure", "recoverable_miss"):
        query = ["agent", "memory"]
        alternative_query = original_query
    elif condition == "intent_drift":
        query = original_query
        alternative_query = original_query + ["unrelated"]
    else:
        query = original_query
        alternative_query = original_query + ["expanded"]

    seen = set()
    seen_evidence = set()
    initial_seen = set()
    retrieved_count = 0
    irrelevant_count = 0
    token_cost = 0
    rounds = 0
    stagnant_rounds = 0
    unnecessary_rounds = 0
    current_query = query
    events = []
    detection_margin = 0.0
    final_scores = {}
    for round_index in range(MAX_ROUNDS):
        round_overhead = AGENT_OVERHEAD_PER_RECOVERY if round_index > 0 else 0
        if token_cost + round_overhead + len(current_query) > TOKEN_BUDGET:
            break
        token_cost += round_overhead
        ranked = retrieve(current_query, group, rng, TOP_K + round_index * 2)
        if round_index == 0:
            detection_margin = ranked[0][0] - ranked[1][0] if len(ranked) > 1 else 0.0
        rounds += 1
        token_cost += len(current_query)
        remaining_budget = max(0, TOKEN_BUDGET - token_cost)
        new_relevant = 0
        new_documents = 0
        for score, memory in ranked:
            memory_cost = len(memory.get("memory_tokens", []))
            if memory_cost > remaining_budget:
                break
            remaining_budget -= memory_cost
            retrieved_count += 1
            token_cost += memory_cost
            final_scores[memory["memory_id"]] = max(score, final_scores.get(memory["memory_id"], float("-inf")))
            if memory["memory_id"] not in seen:
                new_documents += 1
            if is_evidence(memory):
                if memory["memory_id"] not in seen:
                    new_relevant += 1
                seen.add(memory["memory_id"])
                seen_evidence.add(memory["memory_id"])
                if round_index == 0:
                    initial_seen.add(memory["memory_id"])
            else:
                irrelevant_count += 1
            events.append({"query_id": query_id, "document_id": memory["memory_id"],
                           "action": "initial" if round_index == 0 else "recovery",
                           "initial_covered": len(initial_seen) == total_evidence,
                           "recoverable": total_evidence > len(initial_seen),
                           "has_evidence": total_evidence > 0})
        all_covered = total_evidence > 0 and len(seen) == total_evidence
        if round_index > 0 and new_relevant == 0 and (all_covered or total_evidence == 0):
            unnecessary_rounds += 1
        stagnant_rounds = stagnant_rounds + 1 if new_documents == 0 else 0
        if method == "fixed_topk":
            break
        if method == "fixed_round_expansion":
            current_query = alternative_query
            continue
        if method == "failure_count_trigger":
            if prior_failures + stagnant_rounds >= FAILURE_COUNT_THRESHOLD:
                current_query = alternative_query
                stagnant_rounds = 0
            elif round_index < MAX_ROUNDS - 1:
                continue
            else:
                break
            continue
        if method == "fixed_score_trigger":
            if ranked and ranked[0][0] < thresholds["score_threshold"] and round_index < MAX_ROUNDS - 1:
                current_query = alternative_query
                continue
            break
        if method == "coverage_only":
            if total_evidence > 0 and len(seen) == total_evidence:
                break
            current_query = alternative_query
            continue
        if method in ("confidence_margin", "confidence_margin_no_history", "coverage_stop"):
            if method == "coverage_stop" and total_evidence > 0 and len(seen) == total_evidence:
                break
            margin = ranked[0][0] - ranked[1][0] if len(ranked) > 1 else 0.0
            history_trigger = method == "confidence_margin" and prior_failures + stagnant_rounds >= 1
            if (margin < thresholds["margin_threshold"] or history_trigger) and round_index < MAX_ROUNDS - 1:
                current_query = alternative_query
                continue
            break
        break
    recovery_rounds = max(0, rounds - 1)
    final_top = sorted(final_scores, key=final_scores.get, reverse=True)[:10]
    final_evidence = {memory["memory_id"] for memory in evidence}
    return {
        "evidence_recall_at_10": len(final_evidence & set(final_top)) / max(1, total_evidence),
        "new_evidence_recall": len(seen_evidence - initial_seen) / max(1, total_evidence - len(initial_seen)),
        "recovery_steps": float(max(0, rounds - 1)),
        "token_cost": float(token_cost),
        "irrelevant_evidence_rate": irrelevant_count / max(1, retrieved_count),
        "unnecessary_recovery_rate": unnecessary_rounds / max(1, recovery_rounds),
        "events": events,
        "strata": {"query_id": query_id, "initial_covered": len(initial_seen) == total_evidence,
                   "recoverable": total_evidence > len(initial_seen), "has_evidence": total_evidence > 0,
                   "prior_failures": prior_failures},
        "detection": {"label": total_evidence > len(initial_seen), "score": detection_margin},
        "triggered": rounds > 1,
        "recoverable": total_evidence > len(initial_seen),
        "final_context_ids": final_top,
    }


def run_method(method, condition, records, seed, thresholds):
    query_ids = sorted({row["query_id"] for row in records})
    results = [run_case(method, condition, records, query_id, seed, thresholds) for query_id in query_ids]
    if not results:
        return {metric: 0.0 for metric in METRICS}
    excluded = {"recoverable_detection_auroc", "trigger_true_positive_rate", "trigger_false_positive_rate", "trigger_precision"}
    aggregated = {metric: sum(row[metric] for row in results) / len(results) for metric in METRICS if metric not in excluded}
    aggregated["recoverable_detection_auroc"] = 0.5
    tp = sum(1 for row in results if row["triggered"] and row["recoverable"])
    fn = sum(1 for row in results if not row["triggered"] and row["recoverable"])
    fp = sum(1 for row in results if row["triggered"] and not row["recoverable"])
    tn = sum(1 for row in results if not row["triggered"] and not row["recoverable"])
    aggregated["trigger_true_positive_rate"] = tp / max(1, tp + fn)
    aggregated["trigger_false_positive_rate"] = fp / max(1, fp + tn)
    aggregated["trigger_precision"] = tp / max(1, tp + fp)
    aggregated["detection_rows"] = [row["detection"] for row in results]
    aggregated["cases"] = [dict(row["strata"], triggered=row["triggered"], recoverable=row["recoverable"],
        evidence_recall_at_10=row["evidence_recall_at_10"], new_evidence_recall=row["new_evidence_recall"],
        recovery_steps=row["recovery_steps"], token_cost=row["token_cost"],
        unnecessary_recovery_rate=row["unnecessary_recovery_rate"]) for row in results]
    aggregated["final_context_ids"] = [row["final_context_ids"] for row in results]
    aggregated["events"] = [event for row in results for event in row["events"]]
    aggregated["strata"] = [row["strata"] for row in results]
    return aggregated


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: experiment.py <experiment_plan.json> <output_dir>")
    plan = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    output = Path(sys.argv[2])
    output.mkdir(parents=True, exist_ok=True)
    data_path = Path(__file__).resolve().parent / "data" / "synthetic_memory_v1.json"
    data = json.loads(data_path.read_text(encoding="utf-8"))["records"]
    calibration_records = [row for row in data if row["split_id"] == "calibration"]
    records = [row for row in data if row["split_id"] == "evaluation"]
    thresholds_by_seed = {seed: calibrate_thresholds(calibration_records, seed) for seed in plan["seeds"]}
    cache = {}
    for cell in plan["cells"]:
        for seed in plan["seeds"]:
            key = (cell["method"], cell["condition"], seed)
            if key not in cache:
                cache[key] = run_method(cell["method"], cell["condition"], records, seed, thresholds_by_seed[seed])
    for method in {cell["method"] for cell in plan["cells"]}:
        for seed in plan["seeds"]:
            detection_rows = [result["detection_rows"] for (cached_method, _condition, cached_seed), result in cache.items()
                              if cached_method == method and cached_seed == seed]
            score = auroc([row for rows in detection_rows for row in rows])
            for (cached_method, _condition, cached_seed), result in cache.items():
                if cached_method == method and cached_seed == seed:
                    result["recoverable_detection_auroc"] = score
    rows = []
    all_events = []
    all_strata = []
    all_contexts = []
    all_cases = []
    for cell in plan["cells"]:
        for seed in plan["seeds"]:
            key = (cell["method"], cell["condition"], seed)
            if key not in cache:
                cache[key] = run_method(cell["method"], cell["condition"], records, seed, thresholds_by_seed[seed])
            result = cache[key]
            row = {field: cell[field] for field in ("rq_id", "method", "dataset", "condition", "metric", "unit")}
            row.update({"split_id": "default", "seed": seed, "value": result[cell["metric"]]})
            rows.append(row)
            if cell["metric"] == "evidence_recall_at_10":
                all_events.extend(dict(event, method=cell["method"], condition=cell["condition"], seed=seed) for event in result["events"])
                all_strata.extend(dict(stratum, method=cell["method"], condition=cell["condition"], seed=seed) for stratum in result["strata"])
                all_contexts.extend({"query_id": query_id, "final_context_id": document_id, "method": cell["method"],
                                     "condition": cell["condition"], "seed": seed}
                                    for query_id, document_id in zip(sorted({row["query_id"] for row in records}), result["final_context_ids"]))
                all_cases.extend(dict(case, method=cell["method"], condition=cell["condition"], seed=seed) for case in result["cases"])
    (output / "results.json").write_text(json.dumps({"rows": rows, "events": all_events, "strata": all_strata,
        "final_contexts": all_contexts, "cases": all_cases, "calibration": thresholds_by_seed}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
