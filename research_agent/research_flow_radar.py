"""Phase-scoped data contracts for the cross-domain technical radar."""

from copy import deepcopy
import hashlib

from .adapters.research_models import _complete_json
from .canonical import canonical_sha256
from .paths import REPO_ROOT

_PROMPT_PATH = REPO_ROOT / "modules" / "research-flow" / "prompts" / "m2-radar-search.md"
_CARD_FIELDS = ("label", "purpose", "inputs", "outputs", "constraints")
INDEX_SCHEMA = "research-flow-technology-index-0.2"


def extraction_prompt_sha256():
    return hashlib.sha256(_PROMPT_PATH.read_bytes()).hexdigest()


def solution_stage_card(label, description, problem_id, refs):
    card = {"label": label, "problem_id": problem_id, "evidence_refs": list(refs)}
    if description is None:
        card.update({"purpose": "", "inputs": [], "outputs": [], "constraints": [], "status": "legacy_label"})
    else:
        if not isinstance(description, dict):
            raise ValueError("解决阶段需要结构化的功能和输入输出")
        purpose = description.get("purpose")
        if not isinstance(purpose, str) or not 1 <= len(purpose.strip()) <= 500:
            raise ValueError("解决阶段缺少有效的功能描述")
        card["purpose"] = purpose.strip()
        for key in ("inputs", "outputs", "constraints"):
            values = description.get(key)
            minimum = 0 if key == "constraints" else 1
            if (not isinstance(values, list) or not minimum <= len(values) <= 8 or
                    any(not isinstance(value, str) or not 1 <= len(value.strip()) <= 160 for value in values)):
                raise ValueError("解决阶段字段不完整：" + key)
            card[key] = [value.strip() for value in values]
        card["status"] = "defined"
    card["sha256"] = canonical_sha256(card)
    return card


def plan_search(model, stage_card, indexes, retrieval_target=None):
    prompt = _PROMPT_PATH.read_text(encoding="utf-8")
    payload = {
        "task": "radar_search_plan", "stage_card": {key: stage_card[key] for key in _CARD_FIELDS},
        "local_indexes": [{"id": key, "components": item["index"]["components"]} for key, item in indexes.items()],
    }
    if retrieval_target is not None:
        payload["retrieval_target"] = retrieval_target
    plan = _complete_json(model, prompt, payload, strict=True)
    chosen = plan.get("reuse_ids")
    query, gap = plan.get("query"), plan.get("gap")
    if (not isinstance(chosen, list) or len(chosen) > 3 or
            any(not isinstance(key, str) or key not in indexes for key in chosen) or
            type(plan.get("needs_supplement")) is not bool or
            not isinstance(query, str) or len(query) > 500 or not isinstance(gap, str) or len(gap) > 500):
        raise ValueError("技术雷达检索计划格式不正确")
    needs_supplement = plan["needs_supplement"] or not chosen
    if needs_supplement and len(query.strip()) < 2:
        raise ValueError("技术雷达缺少可用的跨领域补查词")
    return {"reuse_ids": list(dict.fromkeys(chosen)), "query": query.strip(),
            "gap": gap.strip(), "needs_supplement": needs_supplement}


def make_index(literature, components, spans, fixture, repositories):
    cited_sources = {row["source_id"] for row in spans}
    source_hashes = {}
    for source_id in cited_sources:
        text = "\n".join(row["text"] for row in spans if row["source_id"] == source_id)
        source_hashes[source_id] = canonical_sha256(text)
    return {"schema_version": INDEX_SCHEMA, "fixture_mode": fixture,
            "extraction_prompt_sha256": extraction_prompt_sha256(),
            "source_hashes": source_hashes, "source_hashes_verified": True,
            "scientific_review_status": "unreviewed",
            "components": [{key: item[key] for key in ("name", "input", "output", "mechanism", "source_domain",
                                                           "prerequisites", "change_point", "required_data", "minimum_validation",
                                                           "source_claim", "transfer_hypothesis", "required_assumptions",
                                                           "minimum_transfer_test", "transfer_failure_conditions")}
                           for item in components],
            "repositories": repositories,
            "literature": {"fixture_mode": fixture, "spans": spans,
                           "hits": [row for row in literature["hits"] if row["source_id"] in cited_sources]}}


def merge_technology(sources, fixture):
    if len(sources) == 1:
        return sources[0]
    result = {"fixture_mode": fixture, "hits": [], "documents": [], "spans": []}
    seen = {key: set() for key in result if key != "fixture_mode"}
    for source in sources:
        for field, identities in seen.items():
            for row in source.get(field, []):
                identity = row["span_id"] if field == "spans" else row["source_id"]
                if identity not in identities:
                    result[field].append(deepcopy(row))
                    identities.add(identity)
    return result
