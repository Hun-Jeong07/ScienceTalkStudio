from copy import deepcopy
import hashlib
import json
from fastapi import HTTPException
from firebase_admin import firestore

MAX_VERSIONS = 200


def verified(version):
    if version is None: return None
    try:
        content = json.dumps({"source": version["source"], "terms": version["terms"]}, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        valid = hashlib.sha256(content).hexdigest() == version["content_sha256"]
    except (KeyError, TypeError, ValueError, UnicodeEncodeError): valid = False
    if not valid: raise HTTPException(409, "용어 자료 내용의 해시가 다릅니다.")
    return deepcopy(version)


class CatalogRepository:
    def __init__(self, repo): self.repo = repo

    def ref(self): return self.repo.db.collection("reference_catalogs").document("science")

    def snapshot(self):
        if hasattr(self.repo, "db"):
            @firestore.transactional
            def read(tx):
                head = self.ref().get(transaction=tx).to_dict() or {"revision": 0, "version_id": None}
                version = self.ref().collection("versions").document(head["version_id"]).get(transaction=tx).to_dict() if head["version_id"] else None
                if head["version_id"] and not version: raise HTTPException(409, "용어 자료 버전을 확인할 수 없습니다.")
                return head, verified(version)
            return read(self.repo.db.transaction(read_only=True))
        with self.repo.lock:
            data = self.repo.read().get("science_catalog", {})
            head = data.get("head", {"revision": 0, "version_id": None})
            version = data.get("versions", {}).get(head["version_id"])
            if head["version_id"] and not version: raise HTTPException(409, "용어 자료 버전을 확인할 수 없습니다.")
            return deepcopy(head), verified(version)

    def version(self, version_id):
        if hasattr(self.repo, "db"):
            result = self.ref().collection("versions").document(version_id).get().to_dict()
        else:
            with self.repo.lock: result = self.repo.read().get("science_catalog", {}).get("versions", {}).get(version_id)
        if not result: raise HTTPException(404, "용어 자료 버전을 찾을 수 없습니다.")
        return verified(result)

    def history(self, offset, limit):
        if hasattr(self.repo, "db"):
            return [d.to_dict() for d in self.ref().collection("versions").order_by("revision", direction=firestore.Query.DESCENDING).offset(offset).limit(limit).stream()]
        with self.repo.lock:
            values = self.repo.read().get("science_catalog", {}).get("versions", {}).values()
            return deepcopy(sorted(values, key=lambda v: v["revision"], reverse=True)[offset:offset+limit])

    def save(self, user, expected, version):
        def validate(profile, head, old):
            if not profile or profile.get("role") != "admin" or not profile.get("approved"):
                raise HTTPException(403, "관리자 권한이 필요합니다.")
            if old:
                if old["fingerprint"] != version["fingerprint"] or old["created_by"] != user.uid or old["parent_revision"] != expected:
                    raise HTTPException(409, "같은 요청 ID의 내용이 다릅니다.")
                return {k: old[k] for k in ("revision", "version_id", "term_count", "operation")}
            if head.get("revision", 0) != expected:
                raise HTTPException(409, "용어 자료가 바뀌었습니다. 최신 자료로 다시 미리보기 하세요.")
            if expected >= MAX_VERSIONS: raise HTTPException(409, "용어 자료 버전 보관 한도에 도달했습니다.")
            return None

        head = {k: version[k] for k in ("revision", "version_id", "term_count", "created_at")}
        if hasattr(self.repo, "db"):
            ref = self.ref(); child = ref.collection("versions").document(version["version_id"])
            @firestore.transactional
            def write(tx):
                profile = self.repo.db.collection("users").document(user.uid).get(transaction=tx).to_dict()
                current = ref.get(transaction=tx).to_dict() or {}
                old = child.get(transaction=tx).to_dict()
                replay = validate(profile, current, old)
                if replay: return replay
                tx.create(child, version); tx.set(ref, head)
                return {k: version[k] for k in ("revision", "version_id", "term_count", "operation")}
            return write(self.repo.db.transaction())
        with self.repo.lock:
            data = self.repo.read(); catalog = data.setdefault("science_catalog", {"head": {}, "versions": {}})
            replay = validate(data["users"].get(user.uid), catalog["head"], catalog["versions"].get(version["version_id"]))
            if replay: return replay
            catalog["versions"][version["version_id"]] = version; catalog["head"] = head
            self.repo.write(data)
            return {k: version[k] for k in ("revision", "version_id", "term_count", "operation")}
