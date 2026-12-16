from copy import deepcopy

from fastapi import HTTPException
from firebase_admin import firestore

from app.schemas.models import now
from app.services.review_source import review_source_hash


class ReviewRepository:
    """구간 수정본과 감사 이력 두 문서를 같은 트랜잭션에 저장한다."""

    def __init__(self, runs):
        self.runs, self.repo = runs, runs.repo

    def records(self, data, run):
        key = f"{run['project_id']}:{run['job_id']}:{run['id']}"
        return data.setdefault("reviews", {}).setdefault(key, {"segments": {}, "edits": {}})

    def collection(self, run, kind):
        return self.runs.collection(run["project_id"], run["job_id"]).document(run["id"]).collection(kind)

    def segments(self, run):
        if hasattr(self.repo, "db"):
            return {doc.id: doc.to_dict() for doc in self.collection(run, "segments").stream()}
        with self.repo.lock:
            return deepcopy(self.records(self.repo.read(), run)["segments"])

    def structure_ref(self, run):
        return self.collection(run, "review_metadata").document("structure")

    def clova_manual_matches(self, run):
        if hasattr(self.repo, "db"):
            value = self.structure_ref(run).get().to_dict() or {}
        else:
            with self.repo.lock:
                value = self.records(self.repo.read(), run).get("structure", {})
        return deepcopy({
            "revision": value.get("clova_manual_revision", 0),
            "links": value.get("clova_manual_matches", {}),
            "unlinked_sentence_ids": value.get("clova_unlinked_sentence_ids", []),
            "event_id": value.get("clova_manual_event_id"),
        })

    def save_clova_manual_matches(self, run, payload, user, fingerprint, source_hash):
        request_id = str(payload.request_id)
        links = deepcopy(payload.links)
        unlinked = list(payload.unlinked_sentence_ids)
        before = self.clova_manual_matches(run)
        event = {"id": request_id, "operation": "CLOVA_MANUAL_MATCH",
                 "editor_uid": user.uid, "editor_name": user.display_name,
                 "created_at": now(), "fingerprint": fingerprint,
                 "source_result_sha256": source_hash, "before": before}
        if hasattr(self.repo, "db"):
            metadata_ref = self.structure_ref(run)
            event_ref = self.collection(run, "edits").document(request_id)

            @firestore.transactional
            def commit(transaction):
                previous = event_ref.get(transaction=transaction).to_dict()
                if previous:
                    if previous.get("fingerprint") != fingerprint or previous.get("editor_uid") != user.uid:
                        raise HTTPException(409, "이미 처리되었거나 다른 수동 매칭 요청입니다.")
                    return previous.get("after", {})
                current = metadata_ref.get(transaction=transaction).to_dict() or {}
                revision = current.get("clova_manual_revision", 0)
                if revision != payload.expected_revision:
                    raise HTTPException(409, "다른 창에서 CLOVA 매칭이 변경되었습니다. 다시 불러오세요.")
                result = {"revision": revision + 1, "links": links,
                          "unlinked_sentence_ids": unlinked, "event_id": request_id}
                transaction.set(metadata_ref, {**current, "source_result_sha256": source_hash,
                                               "clova_manual_revision": revision + 1,
                                               "clova_manual_matches": links,
                                               "clova_unlinked_sentence_ids": unlinked,
                                               "clova_manual_event_id": request_id})
                transaction.create(event_ref, {**event, "after": result})
                return result

            return commit(self.repo.db.transaction())
        with self.repo.lock:
            data = self.repo.read()
            records = self.records(data, run)
            previous = records["edits"].get(request_id)
            if previous:
                if previous.get("fingerprint") != fingerprint or previous.get("editor_uid") != user.uid:
                    raise HTTPException(409, "이미 처리되었거나 다른 수동 매칭 요청입니다.")
                return deepcopy(previous.get("after", {}))
            structure = records.setdefault("structure", {})
            revision = structure.get("clova_manual_revision", 0)
            if revision != payload.expected_revision:
                raise HTTPException(409, "다른 창에서 CLOVA 매칭이 변경되었습니다. 다시 불러오세요.")
            result = {"revision": revision + 1, "links": links,
                      "unlinked_sentence_ids": unlinked, "event_id": request_id}
            structure.update({"source_result_sha256": source_hash,
                              "clova_manual_revision": revision + 1,
                              "clova_manual_matches": links,
                              "clova_unlinked_sentence_ids": unlinked,
                              "clova_manual_event_id": request_id})
            records["edits"][request_id] = {**event, "after": result}
            self.repo.write(data)
            return deepcopy(result)

    def event(self, run, request_id):
        if hasattr(self.repo, "db"):
            return self.collection(run, "edits").document(request_id).get().to_dict()
        with self.repo.lock:
            return deepcopy(self.records(self.repo.read(), run)["edits"].get(request_id))

    def structural_events(self, run, revision, descending=False):
        if hasattr(self.repo, "db"):
            from google.cloud.firestore_v1.base_query import FieldFilter
            direction = firestore.Query.DESCENDING if descending else firestore.Query.ASCENDING
            return [d.to_dict() for d in self.collection(run, "edits").where(filter=FieldFilter("after_structure_revision", "<=", revision)).order_by("after_structure_revision", direction=direction).limit(201).stream()]
        with self.repo.lock:
            events = self.records(self.repo.read(), run)["edits"].values()
            return deepcopy(sorted((e for e in events if 0 < e.get("after_structure_revision", 0) <= revision), key=lambda e: e["after_structure_revision"], reverse=descending)[:201])

    def recent_structural_events(self, run, revision):
        return self.structural_events(run, revision, descending=True)

    def snapshot(self, run):
        if hasattr(self.repo, "db"):
            @firestore.transactional
            def read(transaction):
                metadata = self.structure_ref(run).get(transaction=transaction).to_dict() or {}
                records = {doc.id: doc.to_dict() for doc in self.collection(run, "segments").stream(transaction=transaction)}
                return metadata, records
            return read(self.repo.db.transaction(read_only=True))
        with self.repo.lock:
            records = self.records(self.repo.read(), run)
            return deepcopy((records.get("structure", {}), records["segments"]))

    def project(self, run, originals, metadata, records):
        source_hash = review_source_hash(run)
        if metadata and metadata.get("source_result_sha256") != source_hash:
            raise HTTPException(409, "발화 구성의 원본 참조가 다릅니다.")
        bases = {s["id"]: {**s, "order_key": [i], "source_segment_ids": [s["id"]]} for i, s in enumerate(originals)}
        for key, saved in records.items():
            if saved.get("created_base"):
                if key in bases or saved["created_base"]["id"] != key:
                    raise HTTPException(409, "새 발화의 원본 참조가 다릅니다.")
                bases[key] = saved["created_base"]
        projected = [self.current(base, records.get(key), source_hash) for key, base in bases.items()]
        active = sorted((s for s in projected if s.get("active", True)), key=lambda s: s["order_key"])
        return active, bases, {s["id"]: s["revision"] for s in projected}

    @staticmethod
    def current(base, saved, source_hash):
        if saved is None:
            return deepcopy(base)
        if saved.get("source_result_sha256") != source_hash:
            raise HTTPException(409, "수정본의 원본 참조가 다릅니다.")
        result = {**base, **{key: saved[key] for key in ("text", "speaker", "speaker_id", "status", "revision", "reviewed_by", "modified_by", "updated_at", "start_ms", "end_ms", "timestamp_source", "original_start_ms", "original_end_ms", "original_timestamp_source", "active", "replaced_by", "order_key") if key in saved}}
        dimensions = dict(result.get("review_dimensions", {}))
        if saved.get("review_dimensions"):
            dimensions.update(saved["review_dimensions"])
        if dimensions:
            if result.get("status") == "REVIEWED" and result.get("reviewed_by"):
                dimensions["researcher"] = "MODIFIED" if result.get("text") != base.get("original_text") else "CONFIRMED"
            elif result.get("status") != "REVIEWED":
                dimensions["researcher"] = "UNCONFIRMED"
            if result.get("speaker") != base.get("speaker") or result.get("speaker_id") != base.get("speaker_id"):
                dimensions["speaker"] = "CONFIRMED"
            result["review_dimensions"] = dimensions
        return result

    def save(self, run, base, payload, user, fingerprint):
        source_hash = review_source_hash(run)
        request_id = str(payload.request_id)

        def change(saved, previous):
            current = self.current(base, saved, source_hash)
            if not current.get("active", True):
                raise HTTPException(409, "분할·병합으로 바뀐 발화입니다. 초안을 유지하고 저장본을 다시 불러오세요.")
            if previous:
                if previous.get("operation") or previous["segment_id"] != base["id"] or previous["editor_uid"] != user.uid or previous["fingerprint"] != fingerprint or previous["after"]["revision"] != current["revision"]:
                    raise HTTPException(409, "이미 처리되었거나 다른 내용의 저장 요청입니다. 저장본을 다시 불러오세요.")
                return current, None
            if current["revision"] != payload.revision:
                raise HTTPException(409, "다른 창에서 수정되었습니다. 초안을 보관한 뒤 저장본을 다시 불러오세요.")
            changes = payload.model_dump(include={"text", "speaker", "status"})
            if payload.timing is not None:
                timing = payload.timing.model_dump()
                if any(current[key] != value for key, value in timing.items()):
                    changes.update(timing, timestamp_source="researcher" if timing["start_ms"] is not None else "unknown",
                                   original_start_ms=base.get("original_start_ms", base["start_ms"]), original_end_ms=base.get("original_end_ms", base["end_ms"]),
                                   original_timestamp_source=base.get("original_timestamp_source", base["timestamp_source"]))
            if all(current.get(key) == value for key, value in changes.items()):
                return current, None
            timestamp = now()
            result = {**current, **changes, "revision": current["revision"] + 1, "updated_at": timestamp,
                      "modified_by": user.uid, "reviewed_by": user.uid if payload.status == "REVIEWED" else None}
            dimensions = dict(result.get("review_dimensions", {}))
            if dimensions:
                dimensions["researcher"] = "MODIFIED" if payload.status == "REVIEWED" and result.get("text") != base.get("original_text") else "CONFIRMED" if payload.status == "REVIEWED" else "UNCONFIRMED"
                if result.get("speaker") != base.get("speaker"):
                    dimensions["speaker"] = "CONFIRMED"
                result["review_dimensions"] = dimensions
            event = {"id": request_id, "segment_id": base["id"], "editor_uid": user.uid, "editor_name": user.display_name,
                     "created_at": timestamp, "fingerprint": fingerprint, "source_result_sha256": source_hash,
                     "before": current, "after": result}
            return result, event

        if hasattr(self.repo, "db"):
            segment_ref = self.collection(run, "segments").document(base["id"])
            event_ref = self.collection(run, "edits").document(request_id)

            @firestore.transactional
            def save(transaction):
                saved = segment_ref.get(transaction=transaction).to_dict()
                previous = event_ref.get(transaction=transaction).to_dict()
                result, event = change(saved, previous)
                if event:
                    transaction.set(segment_ref, {**(saved or {}), **result, "source_result_sha256": source_hash})
                    transaction.create(event_ref, event)
                return result

            return save(self.repo.db.transaction())
        with self.repo.lock:
            data = self.repo.read()
            records = self.records(data, run)
            result, event = change(records["segments"].get(base["id"]), records["edits"].get(request_id))
            if event:
                records["segments"][base["id"]] = {**records["segments"].get(base["id"], {}), **result, "source_result_sha256": source_hash}
                records["edits"][request_id] = event
                self.repo.write(data)
            return deepcopy(result)

    def rename_speaker(self, run, bases, targets, from_speaker, to_speaker, speaker_id, request_id, user, fingerprint, structure_revision):
        """Atomically rename every active segment carrying one diarization label."""
        source_hash = review_source_hash(run)
        ids = [segment["id"] for segment in targets]

        def change(saved, previous):
            current = [self.current(bases[key], saved.get(key), source_hash) for key in ids]
            if previous:
                if (previous.get("operation") != "RENAME_SPEAKER" or previous.get("editor_uid") != user.uid
                        or previous.get("fingerprint") != fingerprint
                        or previous.get("after_revisions")
                        != {segment["id"]: segment["revision"] for segment in current}):
                    raise HTTPException(409, "이미 처리되었거나 다른 화자 변경 요청입니다.")
                return current, None
            if any(not segment.get("active", True) or (
                    segment.get("speaker_id") != speaker_id if speaker_id else segment["speaker"] != from_speaker
            ) for segment in current):
                raise HTTPException(409, "화자 발화가 변경되었습니다. 저장본을 다시 불러오세요.")
            expected = {segment["id"]: segment["revision"] for segment in targets}
            if {segment["id"]: segment["revision"] for segment in current} != expected:
                raise HTTPException(409, "화자 발화가 변경되었습니다. 저장본을 다시 불러오세요.")
            timestamp = now()
            updated = [{**segment, "speaker": to_speaker, "revision": segment["revision"] + 1,
                        "updated_at": timestamp, "modified_by": user.uid} for segment in current]
            event = {
                "id": request_id, "operation": "RENAME_SPEAKER", "segment_id": current[0]["id"],
                "editor_uid": user.uid, "editor_name": user.display_name, "created_at": timestamp,
                "fingerprint": fingerprint, "source_result_sha256": source_hash,
                "from_speaker": from_speaker, "to_speaker": to_speaker,
                "speaker_id": speaker_id,
                "before": current[0], "after": updated[0],
                "segment_ids": ids,
                "before_revisions": {segment["id"]: segment["revision"] for segment in current},
                "after_revisions": {segment["id"]: segment["revision"] for segment in updated},
                "after_structure_revision": structure_revision,
            }
            return updated, event

        if hasattr(self.repo, "db"):
            refs = [self.collection(run, "segments").document(key) for key in ids]
            event_ref = self.collection(run, "edits").document(request_id)

            @firestore.transactional
            def commit(transaction):
                saved = {doc.id: doc.to_dict() for doc in self.repo.db.get_all(refs, transaction=transaction)}
                previous = event_ref.get(transaction=transaction).to_dict()
                updated, event = change(saved, previous)
                if event:
                    for segment in updated:
                        existing = saved.get(segment["id"]) or {}
                        transaction.set(self.collection(run, "segments").document(segment["id"]),
                                        {**existing, **segment, "source_result_sha256": source_hash})
                    transaction.create(event_ref, event)
                return updated

            return commit(self.repo.db.transaction())
        with self.repo.lock:
            data = self.repo.read()
            records = self.records(data, run)
            updated, event = change(records["segments"], records["edits"].get(request_id))
            if event:
                for segment in updated:
                    existing = records["segments"].get(segment["id"]) or {}
                    records["segments"][segment["id"]] = {**existing, **segment, "source_result_sha256": source_hash}
                records["edits"][request_id] = event
                self.repo.write(data)
            return deepcopy(updated)

    def restructure(self, run, bases, before, after, expected_revision, request_id, fingerprint, operation, user, undo_stack=None, guards=None, restore_from=None, evidence=None):
        source_hash = review_source_hash(run)
        affected = list(dict.fromkeys([s["id"] for s in before + after + (guards or [])]))

        def change(metadata, saved, previous):
            revision = metadata.get("revision", 0)
            if metadata and metadata.get("source_result_sha256") != source_hash:
                raise HTTPException(409, "발화 구성의 원본 참조가 다릅니다.")
            if previous:
                if (previous.get("operation") != operation or previous["editor_uid"] != user.uid
                        or previous["fingerprint"] != fingerprint or revision != previous["after_structure_revision"]
                        or any(not (saved.get(s["id"]) or {}).get("active", True) or (saved.get(s["id"]) or {}).get("revision") != s["revision"] for s in previous["after_segments"])
                        or any((saved.get(s["id"]) or {}).get("active", True) or (saved.get(s["id"]) or {}).get("revision") != s["revision"] + 1 for s in previous["before_segments"])):
                    raise HTTPException(409, "이미 처리되었거나 변경된 구성 요청입니다. 저장본을 다시 불러오세요.")
                return None
            if revision != expected_revision:
                raise HTTPException(409, "다른 창에서 발화 구성이 바뀌었습니다. 저장본을 다시 불러오세요.")
            if metadata.get("forward_operations", revision) >= 200:
                raise HTTPException(422, "이 실행의 발화 구성 변경 200회 한도에 도달했습니다.")
            for segment in before + (guards or []):
                current = self.current(bases[segment["id"]], saved.get(segment["id"]), source_hash)
                if not current.get("active", True) or current["revision"] != segment["revision"]:
                    raise HTTPException(409, "발화가 수정되었습니다. 저장본을 다시 불러오세요.")
            if restore_from:
                for target in restore_from["segments"]:
                    record = saved.get(target["id"]) or {}
                    if record.get("active", True) or record.get("revision") != target["revision"] or record.get("source_result_sha256") != source_hash:
                        raise HTTPException(409, "삭제 상태가 바뀌었습니다. 선택 항목 전체를 저장하지 않았습니다.")
            elif any(saved.get(s["id"]) is not None for s in after):
                raise HTTPException(409, "새 발화 ID가 이미 사용되었습니다.")
            timestamp = now()
            retired = {s["id"]: {**(saved.get(s["id"]) or {}), **s, "active": False,
                                  "revision": s["revision"] + 1, "replaced_by": [a["id"] for a in after],
                                  "updated_at": timestamp, "modified_by": user.uid, "source_result_sha256": source_hash,
                                  "deleted_by_event_id": request_id if operation in {"DELETE", "DEDUPLICATE"} else None} for s in before}
            created = {s["id"]: ({**saved[s["id"]], **s, "deleted_by_event_id": None} if restore_from else
                                 {**s, "created_base": deepcopy(s), "active": True, "source_result_sha256": source_hash}) for s in after}
            event = {"id": request_id, "operation": operation, "segment_id": (before or after)[0]["id"],
                     "editor_uid": user.uid, "editor_name": user.display_name, "created_at": timestamp,
                     "fingerprint": fingerprint, "source_result_sha256": source_hash,
                     "before": before[0] if before else None, "after": after[0] if after else None, "before_segments": before, "after_segments": after,
                     "before_structure_revision": revision, "after_structure_revision": revision + 1}
            if evidence:
                event["duplicate_evidence"] = deepcopy(evidence)
            if restore_from:
                event["restore_of_event_ids"] = [restore_from["event_ids"][segment["id"]] for segment in after]
                if len(after) == 1:
                    event["restore_of_event_id"] = event["restore_of_event_ids"][0]
            import json
            if len(json.dumps(event, ensure_ascii=False).encode()) > 700_000:
                raise HTTPException(422, "이력이 너무 큽니다. 더 작은 발화로 나누세요.")
            from app.services.review_undo import stack_entry
            return ({**metadata, "revision": revision + 1, "source_result_sha256": source_hash,
                     "forward_operations": metadata.get("forward_operations", revision) + 1,
                     "undo_stack": [*(undo_stack or []), stack_entry(event)], "redo_stack": []}, {**retired, **created}, event)

        return self._commit_structure(run, request_id, affected, change)

    def change_speaker_ids(self, run, bases, targets, source_id, target_id, operation, request_id, user, fingerprint):
        """Apply an approved identity relation while retaining an append-only event."""
        source_hash = review_source_hash(run)
        ids = [segment["id"] for segment in targets]

        def change(metadata, saved, previous):
            if previous:
                if previous.get("operation") != operation or previous.get("editor_uid") != user.uid or previous.get("fingerprint") != fingerprint:
                    raise HTTPException(409, "이미 처리되었거나 다른 화자 ID 변경 요청입니다.")
                return None
            current = [self.current(bases[key], saved.get(key), source_hash) for key in ids]
            if any(segment.get("speaker_id") != source_id or not segment.get("active", True) for segment in current):
                raise HTTPException(409, "화자 발화가 변경되었습니다. 저장본을 다시 불러오세요.")
            updated = []
            for segment in current:
                dimensions = dict(segment.get("review_dimensions", {}))
                dimensions["speaker"] = "CONFIRMED"
                dimensions["researcher"] = "MODIFIED"
                updated.append({**segment, "speaker_id": target_id, "review_dimensions": dimensions,
                                "revision": segment["revision"] + 1, "updated_at": now(), "modified_by": user.uid})
            event = {"id": request_id, "operation": operation, "segment_id": ids[0],
                     "editor_uid": user.uid, "editor_name": user.display_name, "created_at": now(),
                     "fingerprint": fingerprint, "source_result_sha256": source_hash,
                     "source_speaker_id": source_id, "target_speaker_id": target_id,
                     "before": current[0], "after": updated[0], "before_segments": current, "after_segments": updated}
            return ({s["id"]: {**s, "source_result_sha256": source_hash} for s in updated}, event)

        # Use the regular structural transaction, but provide a dedicated event
        # shape so existing undo/redo can restore the identity relation.
        affected = ids
        if hasattr(self.repo, "db"):
            @firestore.transactional
            def commit(transaction):
                previous = self.collection(run, "edits").document(request_id).get(transaction=transaction).to_dict()
                refs = [self.collection(run, "segments").document(key) for key in affected]
                saved = {doc.id: doc.to_dict() for doc in self.repo.db.get_all(refs, transaction=transaction)}
                changed = change({}, saved, previous)
                if changed:
                    segments, event = changed
                    for key, value in segments.items(): transaction.set(self.collection(run, "segments").document(key), value)
                    transaction.create(self.collection(run, "edits").document(request_id), event)
            commit(self.repo.db.transaction()); return
        with self.repo.lock:
            data = self.repo.read(); records = self.records(data, run)
            saved = {key: records["segments"].get(key) for key in affected}
            changed = change({}, saved, records["edits"].get(request_id))
            if changed:
                segments, event = changed
                records["segments"].update(segments); records["edits"][request_id] = event
                self.repo.write(data)

    def replay_speaker_ids(self, run, bases, target, request_id, user, fingerprint, expected_revisions, direction):
        source_hash = review_source_hash(run)
        before = target.get("before_segments", [])
        after = target.get("after_segments", [])
        current_shape, desired_shape = (after, before) if direction == "UNDO" else (before, after)
        ids = [s["id"] for s in current_shape]

        def change(saved, previous):
            if previous:
                if previous.get("operation") != f"SPEAKER_ID_{direction}" or previous.get("replay_of_event_id") != target.get("id") or previous.get("editor_uid") != user.uid or previous.get("fingerprint") != fingerprint:
                    raise HTTPException(409, "이미 처리되었거나 다른 화자 ID 되돌리기 요청입니다.")
                return None
            current = [self.current(bases[key], saved.get(key), source_hash) for key in ids]
            if {s["id"]: s["revision"] for s in current} != expected_revisions:
                raise HTTPException(409, "화자 발화가 변경되었습니다. 저장본을 다시 불러오세요.")
            updated = []
            for current_segment, desired in zip(current, desired_shape):
                if current_segment.get("speaker_id") != (after[0].get("speaker_id") if direction == "UNDO" else before[0].get("speaker_id")):
                    raise HTTPException(409, "화자 ID 관계가 이미 바뀌었습니다.")
                dimensions = dict(desired.get("review_dimensions", current_segment.get("review_dimensions", {})))
                dimensions["researcher"] = "MODIFIED"
                updated.append({**current_segment, "speaker_id": desired.get("speaker_id"), "review_dimensions": dimensions,
                                "revision": current_segment["revision"] + 1, "updated_at": now(), "modified_by": user.uid})
            event = {"id": request_id, "operation": f"SPEAKER_ID_{direction}", "replay_of_event_id": target["id"],
                     "segment_id": ids[0], "editor_uid": user.uid, "editor_name": user.display_name,
                     "created_at": now(), "fingerprint": fingerprint, "source_result_sha256": source_hash,
                     "before": current[0], "after": updated[0], "before_segments": current, "after_segments": updated}
            return ({s["id"]: {**s, "source_result_sha256": source_hash} for s in updated}, event)

        if hasattr(self.repo, "db"):
            @firestore.transactional
            def commit(transaction):
                previous = self.collection(run, "edits").document(request_id).get(transaction=transaction).to_dict()
                refs = [self.collection(run, "segments").document(key) for key in ids]
                saved = {doc.id: doc.to_dict() for doc in self.repo.db.get_all(refs, transaction=transaction)}
                changed = change(saved, previous)
                if changed:
                    segments, event = changed
                    for key, value in segments.items(): transaction.set(self.collection(run, "segments").document(key), value)
                    transaction.create(self.collection(run, "edits").document(request_id), event)
            commit(self.repo.db.transaction()); return
        with self.repo.lock:
            data = self.repo.read(); records = self.records(data, run)
            saved = {key: records["segments"].get(key) for key in ids}
            changed = change(saved, records["edits"].get(request_id))
            if changed:
                segments, event = changed
                records["segments"].update(segments); records["edits"][request_id] = event
                self.repo.write(data)

    def _commit_structure(self, run, request_id, affected, change):

        if hasattr(self.repo, "db"):
            @firestore.transactional
            def commit(transaction):
                metadata = self.structure_ref(run).get(transaction=transaction).to_dict() or {}
                previous = self.collection(run, "edits").document(request_id).get(transaction=transaction).to_dict()
                refs = [self.collection(run, "segments").document(key) for key in dict.fromkeys(affected)]
                saved = {doc.id: doc.to_dict() for doc in self.repo.db.get_all(refs, transaction=transaction)}
                changed = change(metadata, saved, previous)
                if changed:
                    metadata, segments, event = changed
                    transaction.set(self.structure_ref(run), metadata)
                    for key, value in segments.items():
                        transaction.set(self.collection(run, "segments").document(key), value)
                    transaction.create(self.collection(run, "edits").document(request_id), event)
            commit(self.repo.db.transaction())
            return
        with self.repo.lock:
            data = self.repo.read()
            records = self.records(data, run)
            changed = change(records.get("structure", {}), {key: records["segments"].get(key) for key in affected}, records["edits"].get(request_id))
            if changed:
                records["structure"], segments, event = changed
                records["segments"].update(segments)
                records["edits"][request_id] = event
                self.repo.write(data)

    def undo(self, run, stack, target, expected_revision, request_id, fingerprint, user, redo_stack=None):
        return self.replay(run, stack, redo_stack or [], target, expected_revision, request_id, fingerprint, user, "UNDO")

    def redo(self, run, stack, redo_stack, target, expected_revision, request_id, fingerprint, user):
        return self.replay(run, stack, redo_stack, target, expected_revision, request_id, fingerprint, user, "REDO")

    def replay(self, run, undo_stack, redo_stack, target, expected_revision, request_id, fingerprint, user, direction):
        from app.services.review_undo import blocked_reason, operation_kind, stack_entry
        source_hash = review_source_hash(run)
        affected = [s["id"] for s in target["before_segments"] + target["after_segments"]]
        stack = undo_stack if direction == "UNDO" else redo_stack
        label = "되돌리기" if direction == "UNDO" else "다시 실행"
        reference = direction.lower() + "_of_event_id"

        def change(metadata, saved, previous):
            revision = metadata.get("revision", 0)
            if metadata.get("source_result_sha256") != source_hash or target.get("source_result_sha256") != source_hash:
                raise HTTPException(409, "되돌릴 이력의 원본 참조가 다릅니다.")
            if previous:
                if (previous.get("operation") != direction or previous.get(reference) != target["id"]
                        or previous["editor_uid"] != user.uid or previous["fingerprint"] != fingerprint
                        or previous["after_structure_revision"] != revision
                        or any(not (saved.get(s["id"]) or {}).get("active", True) or (saved.get(s["id"]) or {}).get("revision") != s["revision"] for s in previous["after_segments"])):
                    raise HTTPException(409, f"이미 처리되었거나 변경된 {label} 요청입니다. 저장본을 다시 불러오세요.")
                return None
            if revision != expected_revision or not stack or stack[-1]["event_id"] != target["id"]:
                raise HTTPException(409, f"{label} 순서나 발화 구성이 바뀌었습니다. 저장본을 다시 불러오세요.")
            reason = blocked_reason(target, stack[-1], saved, source_hash, direction)
            if reason:
                raise HTTPException(409, reason)
            timestamp = now()
            before = [{k: v for k, v in saved[s["id"]].items() if k not in {"created_base", "source_result_sha256"}} for s in target["after_segments"]]
            restored = [{**s, "active": True, "replaced_by": [], "revision": saved[s["id"]]["revision"] + 1,
                         "modified_by": user.uid, "updated_at": timestamp, "deleted_by_event_id": None} for s in target["before_segments"]]
            records = {s["id"]: {**saved[s["id"]], **s, "source_result_sha256": source_hash} for s in restored}
            for s in before:
                records[s["id"]] = {**saved[s["id"]], "active": False, "replaced_by": [p["id"] for p in restored],
                                    "revision": s["revision"] + 1, "modified_by": user.uid, "updated_at": timestamp,
                                    "deleted_by_event_id": request_id if (direction == "REDO" and operation_kind(target) in {"DELETE", "DEDUPLICATE"} or direction == "UNDO" and operation_kind(target) in {"RESTORE", "RESTORE_DUPLICATE"}) else None}
            remaining_undo = deepcopy(undo_stack[:-1] if direction == "UNDO" else undo_stack)
            remaining_redo = deepcopy(redo_stack[:-1] if direction == "REDO" else redo_stack)
            for entry in remaining_undo + remaining_redo:
                # Rebase only revisions changed by this replay, never intervening human edits.
                for old, new in zip(target["before_segments"], restored):
                    if entry["after_revisions"].get(old["id"]) == old["revision"]:
                        entry["after_revisions"][old["id"]] = new["revision"]
                    if operation_kind(target) in {"RESTORE", "RESTORE_DUPLICATE"} and entry["before_revisions"].get(old["id"]) == saved[old["id"]]["revision"]:
                        entry["before_revisions"][old["id"]] = new["revision"]
            for entry in remaining_undo + remaining_redo:
                for old in before:
                    if entry["before_revisions"].get(old["id"]) == old["revision"]:
                        entry["before_revisions"][old["id"]] = records[old["id"]]["revision"]
            event = {"id": request_id, "operation": direction, reference: target["id"],
                     direction.lower() + "_of_operation": operation_kind(target),
                     "segment_id": (before or restored)[0]["id"], "editor_uid": user.uid, "editor_name": user.display_name,
                     "created_at": timestamp, "fingerprint": fingerprint, "source_result_sha256": source_hash,
                     "before": before[0] if before else None, "after": restored[0] if restored else None, "before_segments": before, "after_segments": restored,
                     "before_structure_revision": revision, "after_structure_revision": revision + 1}
            if target.get("duplicate_evidence"):
                event["duplicate_evidence"] = deepcopy(target["duplicate_evidence"])
            import json
            if len(json.dumps(event, ensure_ascii=False).encode()) > 700_000:
                raise HTTPException(422, f"{label} 이력이 너무 큽니다.")
            (remaining_redo if direction == "UNDO" else remaining_undo).append(stack_entry(event))
            return ({**metadata, "revision": revision + 1, "undo_stack": remaining_undo, "redo_stack": remaining_redo,
                     "forward_operations": metadata.get("forward_operations", revision)}, records, event)

        return self._commit_structure(run, request_id, affected, change)

    def history(self, run, offset, limit):
        if hasattr(self.repo, "db"):
            events = [d.to_dict() for d in self.collection(run, "edits").order_by("created_at", direction=firestore.Query.DESCENDING).offset(offset).limit(limit + 1).stream()]
        else:
            with self.repo.lock:
                records = self.records(self.repo.read(), run)
                events = deepcopy(sorted(records["edits"].values(), key=lambda e: e["created_at"], reverse=True)[offset:offset + limit + 1])
        return {"items": [{k: v for k, v in event.items() if k != "fingerprint"} for event in events[:limit]],
                "next_offset": offset + limit if len(events) > limit else None}
