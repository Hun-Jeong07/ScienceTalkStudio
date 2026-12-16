"""Bounded, sample-driven CLOVA Note XLSX reader.

The confirmed sample stores speaker/time/text in columns B/C/D of a visible
``Contents`` sheet, with metadata above the first utterance.  Styles are never
used as evidence and source text is not corrected.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
import re
import unicodedata
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException

from app.providers.contracts import ProviderTranscript
from app.schemas.models import CanonicalSegment
from app.services.clova_alignment import split_clova_rows

MAX_XLSX_BYTES = 10 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024
MAX_ZIP_ENTRIES = 250
MAX_ROWS = 5000
ADAPTER_VERSION = "clova-note-contents-bcd-v1"
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
DOC_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


@dataclass(frozen=True)
class ParsedSheet:
    name: str
    rows: tuple[dict, ...]


def _xml(zf: ZipFile, name: str):
    try:
        data = zf.read(name)
    except KeyError:
        raise HTTPException(422, "엑셀 내부 문서 구성을 확인할 수 없습니다.") from None
    if len(data) > 16 * 1024 * 1024:
        raise HTTPException(413, "엑셀 내부 문서가 너무 큽니다.")
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        raise HTTPException(422, "손상된 엑셀 XML입니다.") from None


def _open(data: bytes):
    if not 0 < len(data) <= MAX_XLSX_BYTES or not data.startswith(b"PK"):
        raise HTTPException(413 if len(data) > MAX_XLSX_BYTES else 422, "10MiB 이하의 .xlsx 파일을 선택하세요.")
    try:
        zf = ZipFile(BytesIO(data))
        infos = zf.infolist()
    except BadZipFile:
        raise HTTPException(422, "올바른 .xlsx 파일이 아닙니다.") from None
    if len(infos) > MAX_ZIP_ENTRIES or sum(item.file_size for item in infos) > MAX_UNCOMPRESSED_BYTES:
        zf.close()
        raise HTTPException(413, "압축을 푼 엑셀 문서가 안전 한도를 넘습니다.")
    if any(item.flag_bits & 1 for item in infos):
        zf.close()
        raise HTTPException(422, "암호화된 엑셀 문서는 가져올 수 없습니다.")
    return zf


def _shared_strings(zf):
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = _xml(zf, "xl/sharedStrings.xml")
    return ["".join(node.text or "" for node in item.iter(NS + "t")) for item in root.findall(NS + "si")]


def _sheet_paths(zf):
    workbook = _xml(zf, "xl/workbook.xml")
    rels = _xml(zf, "xl/_rels/workbook.xml.rels")
    targets = {item.attrib.get("Id"): item.attrib.get("Target") for item in rels.findall(REL_NS + "Relationship")}
    result = []
    for sheet in workbook.findall("./" + NS + "sheets/" + NS + "sheet"):
        if sheet.attrib.get("state", "visible") != "visible":
            continue
        target = targets.get(sheet.attrib.get(DOC_REL + "id"))
        if not target:
            continue
        path = str(PurePosixPath("xl") / target) if not target.startswith("/") else target.lstrip("/")
        # Resolve the only legal parent reference used by OOXML relationships.
        parts = []
        for part in PurePosixPath(path).parts:
            if part == "..":
                if parts:
                    parts.pop()
            elif part != ".":
                parts.append(part)
        result.append((sheet.attrib.get("name", ""), "/".join(parts)))
    if not result:
        raise HTTPException(422, "표시된 전사 시트를 찾을 수 없습니다.")
    return result


def _cell_value(cell, shared):
    if cell.find(NS + "f") is not None:
        raise HTTPException(422, "전사 열의 수식은 가져올 수 없습니다. 값으로 저장한 뒤 다시 시도하세요.")
    kind = cell.attrib.get("t")
    if kind == "inlineStr":
        return "".join(node.text or "" for node in cell.iter(NS + "t")), kind
    value = cell.findtext(NS + "v")
    if value is None:
        return "", kind
    if kind == "s":
        try:
            return shared[int(value)], kind
        except (ValueError, IndexError):
            raise HTTPException(422, "엑셀 공유 문자열 참조가 손상되었습니다.") from None
    return value, kind


def _time_ms(value, kind):
    text = str(value).strip()
    parts = text.split(":")
    try:
        if len(parts) == 2 and all(re.fullmatch(r"\d+", part) for part in parts):
            minutes, seconds = map(int, parts)
            if seconds < 60:
                return (minutes * 60 + seconds) * 1000
        if len(parts) == 3 and all(re.fullmatch(r"\d+", part) for part in parts):
            hours, minutes, seconds = map(int, parts)
            if minutes < 60 and seconds < 60:
                return (hours * 3600 + minutes * 60 + seconds) * 1000
        if kind in {None, "n"}:
            number = Decimal(text)
            if number.is_finite() and 0 <= number < 1:
                return int(number * Decimal(86_400_000))
    except (ValueError, InvalidOperation):
        pass
    return None


def _parse_sheet(zf, path, name, shared):
    root = _xml(zf, path)
    rows, started, previous = [], False, -1
    for row in root.findall("./" + NS + "sheetData/" + NS + "row"):
        values = {}
        kinds = {}
        for cell in row.findall(NS + "c"):
            match = re.match(r"([A-Z]+)", cell.attrib.get("r", ""))
            if match and match.group(1) in {"B", "C", "D"}:
                values[match.group(1)], kinds[match.group(1)] = _cell_value(cell, shared)
        present = any(str(values.get(key, "")).strip() for key in ("B", "C", "D"))
        timestamp = _time_ms(values.get("C", ""), kinds.get("C"))
        complete = bool(str(values.get("B", "")).strip() and str(values.get("D", "")).strip() and timestamp is not None)
        if not started and not complete:
            continue
        if not complete:
            if present:
                raise HTTPException(422, f"{name} 시트 {row.attrib.get('r', '?')}행의 발화자·시각·발화를 확인하세요.")
            continue
        started = True
        if timestamp < previous:
            raise HTTPException(422, f"{name} 시트의 시각이 앞 행보다 이전입니다.")
        previous = timestamp
        speaker = unicodedata.normalize("NFC", str(values["B"]).strip())
        text = str(values["D"])
        row_number = int(row.attrib.get("r", len(rows) + 1))
        speaker_id = "clova:" + sha256(speaker.encode()).hexdigest()[:16]
        rows.append({"row": row_number, "speaker": speaker, "speaker_id": speaker_id, "start_ms": timestamp, "text": text})
        if len(rows) > MAX_ROWS:
            raise HTTPException(413, "전사 발화 5,000개 한도를 넘습니다.")
    return ParsedSheet(name, tuple(rows))


def inspect_workbook(data: bytes):
    digest = sha256(data).hexdigest()
    with _open(data) as zf:
        shared = _shared_strings(zf)
        sheets = [_parse_sheet(zf, path, name, shared) for name, path in _sheet_paths(zf)]
    candidates = [sheet for sheet in sheets if sheet.rows]
    if not candidates:
        raise HTTPException(422, "B열 발화자, C열 시각, D열 발화가 있는 시트를 찾지 못했습니다.")
    return digest, candidates


def preview_workbook(data: bytes, audio_duration_ms: int):
    digest, sheets = inspect_workbook(data)
    return {
        "adapter_version": ADAPTER_VERSION,
        "workbook_sha256": digest,
        "sentence_layer_preview": {
            sheet.name: split_clova_rows(sheet.rows)[:50] for sheet in sheets
        },
        "sheets": [
            {
                "name": sheet.name,
                "utterance_count": len(sheet.rows),
                "speaker_count": len({row["speaker_id"] for row in sheet.rows}),
                "first_start_ms": sheet.rows[0]["start_ms"],
                "last_start_ms": sheet.rows[-1]["start_ms"],
                "within_audio_duration": sheet.rows[-1]["start_ms"] <= audio_duration_ms + 2000,
            }
            for sheet in sheets
        ],
    }


def normalized_transcript(data: bytes, sheet_name: str, audio_duration_ms: int, mode: str):
    digest, sheets = inspect_workbook(data)
    selected = next((sheet for sheet in sheets if sheet.name == sheet_name), None)
    if selected is None:
        raise HTTPException(422, "미리보기에서 확인한 전사 시트를 선택하세요.")
    if selected.rows[-1]["start_ms"] > audio_duration_ms + 2000:
        raise HTTPException(409, "엑셀의 마지막 시각이 원본 음성 길이를 넘습니다. 같은 녹음인지 확인하세요.")
    segments = [CanonicalSegment(
        id=f"clova-r{row['row']}", start_ms=row["start_ms"], end_ms=None,
        text=row["text"], speaker_id=row["speaker_id"], speaker_label=row["speaker"],
        timestamp_source="provider",
    ) for row in selected.rows]
    transcript = ProviderTranscript(
        provider="clova", model=ADAPTER_VERSION, mode=mode, language="ko",
        text="\n".join(segment.text for segment in segments), segments=segments,
    )
    return digest, selected, transcript


def normalized_sentence_records(parsed: ParsedSheet):
    """Return a conservative sentence layer while keeping parsed rows intact."""
    return split_clova_rows(parsed.rows)
