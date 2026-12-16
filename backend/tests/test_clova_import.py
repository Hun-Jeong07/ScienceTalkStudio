from io import BytesIO
from uuid import uuid4
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi import HTTPException

from app.services.clova_import import normalized_transcript, preview_workbook
from app.providers.contracts import ProviderTranscript
from app.schemas.models import CanonicalSegment
from app.services.validation import compare
from test_transcription import ready, run_all, submit
from test_uploads import OTHER, OWNER, setup


def xlsx(rows, *, sheet="Contents", formula_row=None):
    cells = []
    for number, speaker, timestamp, text in rows:
        def cell(column, value):
            if formula_row == number and column == "D":
                return f'<c r="D{number}"><f>CONCAT("학생","발화")</f><v>0</v></c>'
            return f'<c r="{column}{number}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
        cells.append(f'<row r="{number}">{cell("B", speaker)}{cell("C", timestamp)}{cell("D", text)}</row>')
    worksheet = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' \
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' + "".join(cells) + '</sheetData></worksheet>'
    workbook = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' \
        f'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="{escape(sheet)}" sheetId="1" r:id="rId1"/></sheets></workbook>'
    rels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' \
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
    content_types = '<?xml version="1.0" encoding="UTF-8"?>' \
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>'
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", rels)
        archive.writestr("xl/worksheets/sheet1.xml", worksheet)
    return output.getvalue()


def sample():
    return xlsx([
        (1, "메타데이터", "녹음", "합성 fixture"),
        (5, "교사", "00:00", "질량이 증가하면 빨라진다고 생각해."),
        (6, "학생 1", "00:01", "아니, 나는 그대로라고 생각해."),
    ])


def test_sample_driven_parser_preserves_text_speakers_and_unknown_ends():
    data = sample()
    preview = preview_workbook(data, 2000)
    assert preview["sheets"] == [{
        "name": "Contents", "utterance_count": 2, "speaker_count": 2,
        "first_start_ms": 0, "last_start_ms": 1000, "within_audio_duration": True,
    }]
    digest, sheet, transcript = normalized_transcript(data, "Contents", 2000, "live")
    assert digest == preview["workbook_sha256"] and len(sheet.rows) == 2
    assert transcript.provider == "clova" and transcript.segments[0].speaker_label == "교사"
    assert transcript.segments[0].end_ms is None
    assert transcript.segments[0].text == "질량이 증가하면 빨라진다고 생각해."
    assert transcript.segments[0].speaker_id.startswith("clova:")


def test_parser_rejects_formula_bad_order_and_audio_mismatch():
    with pytest.raises(HTTPException) as formula:
        preview_workbook(xlsx([(5, "교사", "00:00", "값")], formula_row=5), 1000)
    assert formula.value.status_code == 422
    with pytest.raises(HTTPException) as order:
        preview_workbook(xlsx([(5, "교사", "00:02", "먼저"), (6, "학생", "00:01", "뒤로 감")]), 3000)
    assert order.value.status_code == 422
    mismatch = preview_workbook(xlsx([(5, "교사", "00:05", "길이 초과")]), 2000)
    assert mismatch["sheets"][0]["within_audio_duration"] is False
    with pytest.raises(HTTPException) as confirm:
        normalized_transcript(xlsx([(5, "교사", "00:05", "길이 초과")]), "Contents", 2000, "live")
    assert confirm.value.status_code == 409


def test_four_source_alignment_supports_two_clova_rows_inside_one_asr_utterance():
    def ranged(provider):
        return ProviderTranscript(
            provider=provider, model="fixture", mode="live", text="가 나",
            segments=[CanonicalSegment(id=provider + "-1", start_ms=0, end_ms=2000, text="가 나", timestamp_source="provider")],
        )
    clova = ProviderTranscript(
        provider="clova", model="fixture", mode="live", text="가\n나",
        segments=[
            CanonicalSegment(id="c1", start_ms=0, end_ms=None, text="가", speaker_id="clova:a", speaker_label="학생", timestamp_source="provider"),
            CanonicalSegment(id="c2", start_ms=1000, end_ms=None, text="나", speaker_id="clova:a", speaker_label="학생", timestamp_source="provider"),
        ],
    )
    report = compare(
        {key: ranged(key) for key in ("cloudflare", "google", "openrouter")} | {"clova": clova},
        {key: "SUCCEEDED" for key in ("cloudflare", "google", "openrouter", "clova")},
    )
    row = report["segments"][0]
    clova_candidate = next(item for item in row["candidates"] if item["provider"] == "clova")
    assert clova_candidate["text"] == "가 나" and len(clova_candidate["segments"]) == 2
    assert row["status"] == "AGREED" and row["alignment_confidence"] == "MEDIUM"
    assert row["agreement_evidence"] == {
        "exact_text_support": 4, "represented_providers": 4,
        "successful_providers": 4, "majority_is_not_ground_truth": True,
    }


def test_authenticated_preview_confirm_raw_preservation_and_four_result_review(setup):
    client, app, path, _, job = ready(setup)
    run = submit(client, path, "success")[0].json()
    run_all(app)
    review_path = f"{path}/{run['id']}/transcript"
    before_import = client.get(review_path, headers=OWNER).json()
    first = before_import["segments"][0]
    edited_text = first["text"] + " 연구자 확인"
    edited = client.patch(
        f"{review_path}/segments/{first['id']}", headers=OWNER,
        json={"request_id": str(uuid4()), "revision": first["revision"], "text": edited_text,
              "speaker": "검토 화자", "status": "REVIEWED"},
    )
    assert edited.status_code == 200
    base = f"{path}/{run['id']}/clova-import"
    data = sample()
    content = {"Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
    assert client.post(base + "/preview", content=data, headers=content).status_code == 401
    assert client.post(base + "/preview", content=data, headers={**OTHER, **content}).status_code == 404
    preview = client.post(base + "/preview", content=data, headers={**OWNER, **content})
    assert preview.status_code == 200
    info = preview.json()
    headers = {
        **OWNER, **content,
        "X-ScienceTalk-Workbook-SHA256": info["workbook_sha256"],
        "X-ScienceTalk-Source-SHA256": info["source_audio_sha256"],
        "X-ScienceTalk-Same-Recording": "confirmed",
    }
    imported = client.post(base + "/confirm?sheet=Contents", content=data, headers=headers)
    assert imported.status_code == 200, imported.text
    assert imported.json()["providers"]["clova"]["status"] == "SUCCEEDED"
    assert (app.state.transcription.folder(job["id"], run["id"]) / "clova-source.xlsx").read_bytes() == data
    result = client.get(f"{path}/{run['id']}/results/clova", headers=OWNER).json()
    assert result["raw"]["workbook_sha256"] == info["workbook_sha256"]
    transcript = client.get(review_path, headers=OWNER)
    assert transcript.status_code == 200, transcript.text
    assert transcript.json()["segments"][0]["id"] == first["id"]
    assert transcript.json()["segments"][0]["text"] == edited_text
    assert any(candidate["provider"] == "CLOVA Note" for row in transcript.json()["segments"] for candidate in row["candidates"])
    pipeline = client.post(
        f"{path}/{run['id']}/validation/preview", headers=OWNER,
        json={"perform_vad": False},
    )
    assert pipeline.status_code == 200, pipeline.text
    assert "clova" in pipeline.json()["result"]["capture"]["result_hashes"]
    assert "boundary_reconstruction" in pipeline.json()["result"]["capture"]
    assert any(
        candidate["provider"] == "clova"
        for unit in pipeline.json()["result"]["units"]
        for candidate in unit["candidates"]
    )
    different = xlsx([(5, "교사", "00:00", "다른 원문")])
    assert client.post(base + "/confirm?sheet=Contents", content=different, headers=headers).status_code == 409


def test_manual_clova_matching_and_quality_report_are_append_only(setup):
    client, app, path, _, _ = ready(setup)
    run = submit(client, path, "success")[0].json()
    run_all(app)
    base = f"{path}/{run['id']}/clova-import"
    data = sample()
    content = {"Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
    preview = client.post(base + "/preview", content=data, headers={**OWNER, **content}).json()
    imported = client.post(base + "/confirm?sheet=Contents", content=data, headers={
        **OWNER, **content,
        "X-ScienceTalk-Workbook-SHA256": preview["workbook_sha256"],
        "X-ScienceTalk-Source-SHA256": preview["source_audio_sha256"],
        "X-ScienceTalk-Same-Recording": "confirmed",
    })
    assert imported.status_code == 200
    matches = client.get(f"{path}/{run['id']}/transcript/clova-matches", headers=OWNER)
    assert matches.status_code == 200 and matches.json()["status"] == "AVAILABLE"
    body = matches.json()
    sentence_id = body["sentences"][0]["id"]
    axis_id = body["common_time_axis"][0]["id"]
    saved = client.post(f"{path}/{run['id']}/transcript/clova-matches", headers=OWNER, json={
        "request_id": str(uuid4()), "expected_revision": 0,
        "links": {sentence_id: [axis_id]}, "unlinked_sentence_ids": [],
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["manual"]["revision"] == 1
    assert any(item["status"] == "MANUAL_LINKED" for item in saved.json()["matches"])
    current = client.get(f"{path}/{run['id']}/transcript", headers=OWNER)
    assert current.status_code == 200, current.text
    quality = client.get(f"{path}/{run['id']}/transcript/quality", headers=OWNER)
    assert quality.status_code == 200, quality.text
    assert quality.json()["can_export"] is True


def test_google_only_success_can_open_review(setup):
    client, app, path, _, _ = ready(setup)
    run = submit(client, path, "success")[0].json()
    run_all(app)
    stored = app.state.transcription.repo.get(run["project_id"], run["job_id"], run["id"])
    providers = {
        key: ({**state, "status": "FAILED", "error_code": "fixture"} if key != "google" else state)
        for key, state in stored["providers"].items()
    }
    app.state.transcription.repo.update(stored, providers=providers, status="PARTIAL")
    response = client.get(f"{path}/{run['id']}/transcript", headers=OWNER)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"]["provider"] == "google"
    assert body["segments"] and body["segments"][0]["candidates"][0]["provider"] == "Google STT V2"
