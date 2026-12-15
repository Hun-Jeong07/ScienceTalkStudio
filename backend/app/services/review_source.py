"""Stable review-source selection shared by review storage and rendering."""
import hashlib
import json

from fastapi import HTTPException

RESULT_ORDER = ("cloudflare", "google", "openrouter", "clova")


def successful_providers(run):
    return [key for key in RESULT_ORDER if run.get("providers", {}).get(key, {}).get("status") == "SUCCEEDED"]


def anchor_provider(run):
    keys = successful_providers(run)
    if not keys:
        raise HTTPException(409, "완료된 전사 결과가 필요합니다.")
    return keys[0]


def review_source_hash(run):
    """Keep legacy Cloudflare review hashes stable; support non-CF partial runs."""
    key = anchor_provider(run)
    digest = run["providers"][key].get("result_sha256")
    if not isinstance(digest, str) or len(digest) != 64:
        raise HTTPException(409, "검토 원본 해시를 확인할 수 없습니다.")
    return digest


def evidence_hash(run):
    evidence = {
        key: run["providers"][key].get("result_sha256")
        for key in successful_providers(run)
    }
    return hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()
