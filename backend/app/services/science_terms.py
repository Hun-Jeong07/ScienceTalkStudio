import csv
import hashlib
import io
import json
import hmac
import secrets
from fastapi import HTTPException
from pydantic import ValidationError
from app.repositories.science_terms import CatalogRepository
from app.schemas.science_terms import ScienceTerm
from app.schemas.models import now
from app.services.export import safe_cell

COLUMNS = list(ScienceTerm.model_fields)
MAX_ROWS = 500


def encode(value): return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
def fingerprint(value): return hashlib.sha256(encode(value)).hexdigest()


def parse(payload):
    text = payload.file_text.lstrip("\ufeff")
    try: size = len(text.encode("utf-8"))
    except UnicodeEncodeError: raise HTTPException(422, "UTF-8 텍스트를 확인하세요.") from None
    if size > 524288 or "\0" in text or "\ufffd" in text:
        raise HTTPException(422, "UTF-8 CSV/JSON 파일을 512KiB 이하로 준비하세요.")
    try:
        if payload.file_name.lower().endswith(".json"):
            rows = json.loads(text)
            if isinstance(rows, dict):
                allowed = {"terms", "source", "revision", "version_id", "term_count", "operation", "created_at", "restored_from", "content_sha256"}
                if "terms" not in rows or set(rows) - allowed: raise ValueError()
                if "source" in rows and rows["source"] != payload.source.model_dump():
                    raise HTTPException(422, "파일의 출처와 입력한 출처가 다릅니다. 같은 출처 정보를 확인하세요.")
                rows = rows["terms"]
        else:
            reader = csv.DictReader(io.StringIO(text, newline=""))
            if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames) or "term" not in reader.fieldnames or set(reader.fieldnames) - set(COLUMNS): raise ValueError()
            rows = []
            for row in reader:
                if len(rows) >= MAX_ROWS + 1: raise ValueError()
                related = row.get("relatedTerms", "")
                row["relatedTerms"] = json.loads(related) if related.strip().startswith("[") else [v.strip() for v in related.split(";") if v.strip()]
                rows.append(row)
        if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS: raise ValueError()
    except (ValueError, TypeError, AttributeError, csv.Error, RecursionError):
        raise HTTPException(422, "term 열을 포함한 CSV 또는 terms 배열 JSON을 확인하세요. 용어는 1~500개입니다.") from None
    terms, seen = [], set()
    for index, row in enumerate(rows):
        try: term = ScienceTerm.model_validate(row).model_dump()
        except (ValidationError, TypeError): raise HTTPException(422, f"{index+1}번 용어의 필드/길이/관련 용어 형식을 확인하세요.") from None
        if term["term"] in seen: raise HTTPException(422, f"{index+1}번 용어의 표기가 중복됐습니다.")
        seen.add(term["term"]); terms.append(term)
    content = {"source": payload.source.model_dump(), "terms": terms}
    try: size = len(encode(content))
    except UnicodeEncodeError: raise HTTPException(422, "용어와 출처의 UTF-8 표기를 확인하세요.") from None
    if size > 409600: raise HTTPException(422, "저장할 용어 자료는 400KiB 이하로 나누세요.")
    return content


def metadata(version):
    return {k: version[k] for k in ("revision", "version_id", "term_count", "operation", "source", "created_at", "restored_from", "content_sha256")}


class ScienceCatalog:
    def __init__(self, repo):
        self.repo = CatalogRepository(repo)
        self.preview_key = secrets.token_bytes(32)

    def preview_token(self, digest, revision, uid):
        return hmac.new(self.preview_key, encode([digest, revision, uid]), hashlib.sha256).hexdigest()

    def current(self):
        head, version = self.repo.snapshot()
        if not version: return {"revision": 0, "version_id": None, "term_count": 0, "source": None, "terms": []}
        if head["revision"] != version["revision"]: raise HTTPException(409, "용어 자료의 현재 버전 참조가 다릅니다.")
        if version["content_sha256"] != fingerprint({"source": version["source"], "terms": version["terms"]}):
            raise HTTPException(409, "용어 자료 내용의 해시가 다릅니다.")
        return {**metadata(version), "terms": version["terms"]}

    def preview(self, payload, user):
        content = parse(payload)
        current = self.current()
        old = {t["term"]: t for t in current["terms"]}; new = {t["term"]: t for t in content["terms"]}
        digest = fingerprint(content)
        return {**content, "preview_sha256": digest, "preview_token": self.preview_token(digest, current["revision"], user.uid), "expected_revision": current["revision"],
                "term_count": len(new), "added": len(new.keys()-old.keys()), "removed": len(old.keys()-new.keys()),
                "changed": sum(new[k] != old[k] for k in new.keys() & old.keys())}

    def commit(self, payload, user):
        content = parse(payload)
        if fingerprint(content) != payload.preview_sha256: raise HTTPException(409, "미리보기 내용이 바뀌었습니다. 다시 확인하세요.")
        try: old = self.repo.version(str(payload.request_id))
        except HTTPException as exc:
            if exc.status_code != 404: raise
            old = None
        if old is None and not hmac.compare_digest(payload.preview_token, self.preview_token(payload.preview_sha256, payload.expected_revision, user.uid)):
            raise HTTPException(409, "미리보기 인증이 바뀌었습니다. 다시 미리보기 하세요.")
        return self.save(content, payload.request_id, payload.expected_revision, user, "IMPORT", None)

    def restore(self, payload, user):
        old = self.repo.version(str(payload.version_id))
        return self.save({"source": old["source"], "terms": old["terms"]}, payload.request_id, payload.expected_revision, user, "RESTORE", old["version_id"])

    def save(self, content, request_id, expected, user, operation, restored_from):
        version = {**content, "version_id": str(request_id), "parent_revision": expected, "revision": expected+1,
                   "term_count": len(content["terms"]), "operation": operation, "restored_from": restored_from,
                   "created_by": user.uid, "created_at": now(),
                   "content_sha256": fingerprint(content),
                   "fingerprint": fingerprint({**content, "operation": operation, "restored_from": restored_from, "expected_revision": expected})}
        return self.repo.save(user, expected, version)

    def export(self, format, version_id=None):
        version = self.repo.version(version_id) if version_id else None
        catalog = {**metadata(version), "terms": version["terms"]} if version else self.current()
        if format == "json": return json.dumps(catalog, ensure_ascii=False, indent=2), "application/json"
        stream = io.StringIO(newline=""); writer = csv.writer(stream); writer.writerow(COLUMNS)
        for term in catalog["terms"]:
            writer.writerow([safe_cell(json.dumps(term[k], ensure_ascii=False) if isinstance(term[k], list) else term[k]) for k in COLUMNS])
        return "\ufeff"+stream.getvalue(), "text/csv"


def match_catalog(review, catalog_service, project_id, job_id, run_id, user, payload):
    transcript = review.get(project_id, job_id, run_id, user)
    segments = transcript["segments"]
    if len(segments) > 1000 or sum(len(s["text"]) + len(s["original_text"]) for s in segments) > 100000:
        raise HTTPException(422, "용어 확인은 활성 1,000발화·원문/수정본 합계 100,000자까지입니다.")
    catalog = catalog_service.current()
    query = payload.query.strip().casefold()
    terms = [t for t in catalog["terms"] if not query or query in " ".join(str(t[k]) for k in ("term", "normalizedTerm", "subjectArea", "curriculumCode")).casefold()]
    rows = []; total = 0
    summary = {t["term"]: {"term": t["term"], "saved_occurrences": 0, "original_occurrences": 0, "matched_segments": 0} for t in terms}
    for segment in segments:
        offsets = [0]
        for character in segment["text"]: offsets.append(offsets[-1] + (2 if ord(character) > 0xFFFF else 1))
        for term in terms:
            literal = term["term"]
            saved, original = segment["text"].count(literal), segment["original_text"].count(literal)
            if not saved and not original: continue
            item = summary[literal]; item["saved_occurrences"] += saved; item["original_occurrences"] += original; item["matched_segments"] += 1
            if payload.offset <= total < payload.offset + payload.limit:
                spans = []; start = 0
                for _ in range(min(saved, 5)):
                    found = segment["text"].find(literal, start); end = found + len(literal)
                    spans.append({"start": offsets[found], "end": offsets[end]}); start = end
                rows.append({"segment_id": segment["id"], "entry": term, "saved_occurrences": saved,
                             "original_occurrences": original, "spans": spans, "spans_limited": saved > 5,
                             "status": segment["status"], "manually_added": bool(segment.get("manually_added"))})
            total += 1
    return {"project_id": project_id, "job_id": job_id, "run_id": run_id,
            "catalog": {k: v for k, v in catalog.items() if k != "terms"}, "query": payload.query,
            "matched_terms": [v for v in summary.values() if v["matched_segments"]], "items": rows, "total": total,
            "offset": payload.offset, "limit": payload.limit, "next_offset": payload.offset+payload.limit if payload.offset+payload.limit < total else None,
            "source_sha256": transcript["source"]["source_sha256"], "result_sha256": transcript["source"]["result_sha256"],
            "structure_revision": transcript["structure_revision"], "segment_revisions": {s["id"]: s["revision"] for s in segments},
            "scope": "active_server_saved", "method": "literal_case_sensitive_nonoverlapping_term_only", "complete_counts": True}
