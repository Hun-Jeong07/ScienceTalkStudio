# 0.40 데이터와 상태 계약

이 문서는 현재 구현을 설명합니다. Firestore 운영 전환 계획을 현재 저장 방식으로 오인하지 않도록 로컬 파일과 문서를 구분합니다. 입력/명시적 응답 모델의 필드·타입·상한은 [실제 OpenAPI](api-schema.json)와 `backend/app/schemas/`, 동적 응답은 대응 API/서비스 및 SDK 통합 테스트가 기준입니다.

## 계정과 프로젝트

- `users/{uid}`: 현재 승인 여부·서버 역할·이름/이메일·생성 시각. 클라이언트가 관리자 역할을 주장해도 신뢰하지 않습니다. 역할 변경은 관리자 경로, 최초 관리자는 운영자 CLI의 별도 절차입니다.
- `projects/{projectId}`: 소유자·제목/설명·공유 UID·보관 상태·생성/수정 시각·revision. 공유자는 승인 후 해당 프로젝트를 읽고, 생성/전사/수정은 소유자 역할 검사를 거칩니다. 관리자가 타인 연구 자료를 우회 조회하는 일반 권한은 없습니다.
- 프로젝트 삭제 UI는 `archived=true`인 보관입니다. 물리 자료 삭제가 아닙니다.

## 녹음·전사 실행

- `projects/{p}/jobs/{j}`: 원본 파일명·크기·SHA-256·사용 확인·참여 인원·업로드 바이트·만료 시각·오디오 메타데이터·revision. `UPLOADING → VALIDATING → READY`가 정상 흐름이며 `FAILED/CANCELLED/EXPIRED`는 별도 종료 상태입니다. `READY`는 전사 완료가 아닙니다. MP3/WAV만 허용하고 학생 외 사용 허가 자료 확인을 요구합니다.
- `projects/{p}/jobs/{j}/runs/{r}`: 모드·녹음 해시·분할 전략/계획 해시·부모 실행·제공자별 상태/결과 해시·revision·외부 호출 수. 실행 상태는 `QUEUED/RUNNING/SUCCEEDED/PARTIAL/FAILED/CANCELLED`, 제공자는 `PENDING/RUNNING/SUCCEEDED/FAILED/UNKNOWN/CANCELLED/SKIPPED`입니다. 전송 여부가 미확정인 `UNKNOWN`을 자동 재전송하지 않습니다.
- 정규화된 제공자 결과는 provider/model/mode/language/text/segments를 가지며 원문·발화 ID·화자 ID·신뢰도·시작/끝·시각 출처를 보존합니다. 시각 출처 `provider/chunk/forced_alignment/unknown/mock`의 차이를 숨기지 않습니다. 실제 강제 정렬 모델을 실행했다는 뜻은 아닙니다.

원본 음성은 `LOCAL_DATA_DIR/private-audio/{인증 모드/프로젝트 해시}/{job UUID}/original.audio`, 실행별 제공자 원본은 그 아래 `runs/{run UUID}/{provider}.json` 등 비공개 파일에 있습니다. 원본 크기/해시를 검증하고 허가된 API로만 읽습니다. 이 경로는 GCS/Firebase Storage가 아닙니다. 네임스페이스 해시는 가명 경로 구분이며 익명화 보장은 아닙니다.

## 편집·이력

- run 하위 `segments/{id}`는 연구자 수정본입니다. 수정 전 발화는 정규화 ASR에서 투영하고, 수정 후 본문/화자/상태·시각·revision·확인자/수정자·원본 참조를 별도 보존합니다.
- `review_metadata/structure`는 발화 구성 revision과 원본 참조입니다. 분할/병합·추가/삭제·중복 제외·복원은 활성/비활성·원본 발화 ID/부모/순서 참조를 보존합니다. 되돌리기/다시 실행도 이력을 추가하며 기존 이력을 지우지 않습니다.
- `edits/{requestId}`는 전후 자료·원본 참조·작업/요청 지문·구성 revision·행위자·시각입니다. 같은 요청의 재전달은 한 번만 적용하고 다른 내용·오래된 revision은 409로 거부합니다.
- 연구자 상태는 `NEEDS_REVIEW/REVIEWED/UNRESOLVED`입니다. ASR 일치/자동 후보와 연구자 확인은 다른 축입니다. 검토 완료에도 실제 확인자와 비어 있지 않은 저장 텍스트가 필요합니다.

## 보존본·시간·평가

- `runs/{r}/snapshots/{id}`: `PREPARING/READY/CANCELLED`와 당시 녹음/검토/이력 해시·수량/바이트·구성 버전. 별도 `job/snapshots/{id}/transcript.json`, `history.json`에 불변 파일을 보관합니다. ASR 파일 없이 조회할 수 있지만 정규화 원문 참조도 포함합니다.
- `study_sessions/{id}`와 하위 `events`: 조건·동일 녹음/결과 참조·revision·확인된 활동 시간·제외 공백·상태/사유. `RUNNING/PAUSED/COMPLETED/EXCLUDED`를 구분합니다. `users/{uid}/study_state/active`는 본인 진행 포인터입니다.
- `validation_reports/{id}`: 여섯 단계 근거/미분석·모드/설정·녹음/결과/검토/용어 버전·우선순위/분모·부모/선택 정보를 불변 저장합니다. 자동 후보는 연구자 확인이 아닙니다.
- `evaluation_reports/{id}`: 독립 기준문·명시적 판정/미판정·당시 텍스트·지표/분모·측정·엔진/정규화·SHA. 선택 근거의 전체 공개 JSON은 하위 `evidence/validation`에 별도 복사하고 평가 문서와 원자 생성합니다. 두 문서와 원래 검증 보고서는 독립 보존 대상입니다.

자료를 보관할 때 현재 소유/공유·승인 권한을 다시 검사합니다. SHA-256은 무결성 검사를 위한 것이며 전자서명이나 연구 정확도 증명이 아닙니다. 과거 보고서는 당시 버전을 보존하며 현재 편집본으로 갱신하지 않습니다.

## 운영 자료와 저장 대체

`reference_catalogs/science` 및 버전은 연구자가 출처/권한을 확인해 올린 용어 자료입니다. 등록만으로 공식 교육과정 인증을 뜻하지 않습니다. `operational_settings/usage`와 이력은 전송/요청 한도이며 실제 청구 정산이 아닙니다. 보존 정책·보호·삭제 요청은 별도 메타데이터이며 현재 승인은 실제 삭제 허가/실행이 아닙니다.

접근 기록은 기본 꺼짐이며, 승인된 설정에서만 연구 자료와 분리된 로컬 SQLite/HMAC 가명 참조로 저장합니다. 원문/이메일/토큰/IP를 기록하지 않는 경계는 `access-audit.md`에 있습니다. 이 SQLite는 연구 전사 DB를 대체하는 서버가 아닙니다.

Mock은 같은 논리 경로를 `LOCAL_DATA_DIR/mock-data.json`의 프로젝트/작업/실행/수정본·`retention_documents` 등의 맵으로 저장합니다. 실제 Firebase 모드는 Auth/Firestore SDK이며 실패 시 Mock으로 전환하지 않습니다. 단일 프로세스 로컬 디스크와 JSON을 분산 운영 저장소라고 주장하지 않습니다. 독립 수명·실제 삭제 실행은 F1, 영속 클라우드 작업은 F4/E4에 남습니다.
