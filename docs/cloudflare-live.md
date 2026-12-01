# Cloudflare 실제 전사

2026-11-25, Workers Free 계정에서 약 9.8초의 로컬 TTS 합성 한국어 WAV를 실제 REST API로 전사했습니다. 실제 호출 1회, Firestore SUCCEEDED, 제공자 원본 응답·정규화 전사문과 파일 해시를 확인했습니다. 실제 학생 자료는 사용하지 않았습니다. Firebase Spark, Workers Free, 기존 VM·클라우드 자원·IAM은 변경하지 않았습니다.

## 설정과 사용

기존 `backend/.env`의 Firebase 설정을 유지하고 아래 항목을 설정합니다. 이 PC에는 사용자가 서버 키를 저장했습니다. 키는 채팅·프런트엔드·Git에 넣지 않습니다.

```dotenv
AUTH_MODE=firebase
ASR_MODE=cloudflare
CLOUDFLARE_ACCOUNT_ID=계정_ID
CLOUDFLARE_API_TOKEN=서버_토큰
CLOUDFLARE_DAILY_CALL_LIMIT=240
CLOUDFLARE_DAILY_AUDIO_SECONDS=7200
FFMPEG_PATH=ffmpeg
```

설정 후 API를 재시작합니다. 화면에서 음성·작업 → 허가된 학생 녹음 외 MP3/WAV 업로드 → 전사·결과 → Cloudflare 전송 확인 → Cloudflare 실제 전사 순서로 실행합니다. 공유 사용자는 조회만 가능합니다. 모의 실행은 접힌 별도 항목에 유지하며 합성 문구와 실제 결과를 구분합니다. Google STT와 OpenRouter는 SKIPPED/미연결로 표시하고 호출하지 않습니다.

모의 실행과 다른 명시적 접수 API는 `POST /api/v1/projects/{projectId}/jobs/{jobId}/runs/cloudflare`입니다. UUID request_id와 `consent=cloudflare_authorized_non_student`가 필요합니다. 동일 요청 ID를 재전송해도 새 실행을 만들지 않습니다. `ASR_MODE=mock`이면 503이며 실제 전사 실패를 합성 결과로 대체하지 않습니다. 일반 로컬 실행에서 실제 ASR은 Firebase 인증 모드만 허용합니다. 테스트 환경의 실제 HTTP 실행기는 외부 요청을 차단합니다.

## 처리와 저장

- 원본 해시를 다시 검사하고 FFmpeg로 30초 이하 16kHz mono WAV를 생성합니다. 각 조각은 2MiB 이하, 로컬 파일 프로토콜/형식 제한, 추출 timeout 30초입니다. 처리 후 임시 WAV를 제거합니다.
- 기본은 고정 30초/중첩 0입니다. 새 실행에 로컬 VAD 경계(최대 30초/0.2초 중첩)를 선택하고 계획/모드/해시를 고정할 수 있습니다. 중첩 원문을 보존하고 동일/앞뒤 부분 표기의 중복 후보를 듣기·미리보기·선택 제외/복원으로 검토합니다. 자동 제거·화자 분리·ROVER는 미구현입니다. 경계에서 인식이 약해질 수 있습니다. 스테레오는 mono로 혼합합니다. 상세: [VAD 분할 선택](speech-activity.md).
- 조각별 원본 응답과 원본 시간 오프셋을 적용한 정규화 전사문을 비공개 파일로 보존합니다. 합친 텍스트는 조각 사이에 줄바꿈만 추가하며 발화·부정·수치·단위를 교정하지 않습니다. 제공자가 숫자나 표기를 변환할 수 있으므로 연구자 검토가 필요합니다.
- Firestore에는 실행 모드·소유자·원본 SHA·진행 조각·상태·최종 결과 해시를 저장합니다. 최종 결과 조회 시 SHA-256을 대조합니다. 시간 정보가 없으면 chunk 범위, 잘못된 시간은 unknown이며 정밀도를 만들어내지 않습니다.
- 결과·원본은 이 서버의 비공개 디스크에 있습니다. Firestore 문서만으로 파일 복원은 불가합니다. 실제 결과의 '편집기에서 열기'로 수정본과 이력을 Firestore에 저장하고 내보낼 수 있습니다. 기존 합성 샘플과는 별도입니다. 상세: `live-review.md`.

## 재시작·취소·한도

조각 전송 직전에 내구성 있는 전송 의도와 일일 예약을 기록합니다. 결과가 저장된 조각은 재사용하고, 전송 의도만 남은 조각은 UNKNOWN으로 종료하여 자동 재전송하지 않습니다. 응답 직후 디스크/DB 기록 전 중단은 실제 접수 여부가 불확실할 수 있습니다. `external_asr_calls`는 보수적인 전송 시도 수이며 제공자가 확정한 과금 횟수가 아닙니다. 날짜·설정 계정이 바뀌어도 같은 실행 조각의 전송 의도를 확인합니다.

타임아웃·전송 오류·상위 서버 오류는 미확정으로 종료합니다. 자동 네트워크 재시도와 실제 실행용 실패 재시도 버튼은 없습니다. 사용자가 새 실행을 직접 접수하면 파일 전체를 다시 보낼 수 있으므로 이전 미확정 실행을 먼저 확인해야 합니다. 확정 저장된 조각은 실패 후에도 보존하지만 현재 UI는 완료된 최종 결과만 제공합니다.

취소는 이미 전송한 HTTP 요청을 되돌리지 않습니다. 완료 결과를 보존하고 다음 조각을 보내지 않습니다. 다음 조각마다 사용자 승인·프로젝트 소유권·보관 상태를 재검사합니다.

기본 일일 예약 한도는 UTC 기준 240회/7,200초이며 낮출 수 있습니다. 이 PC·인증 프로젝트·계정의 로컬 보호 한도로, 다른 앱·PC의 사용량이나 Cloudflare 잔여 무료량은 포함하지 않습니다. 날짜가 바뀌어도 기존 미확정 예약을 자동으로 환불하거나 재전송하지 않습니다. 로컬 원장·전송 의도를 삭제하면 보호 근거가 사라지므로 임의 삭제하지 않습니다.

Cloudflare Workers Free는 일일 무료 할당 초과 시 요청을 거부합니다. 프로그램은 요금제를 변경하지 않습니다. 유료 계정으로 바뀌면 무료 청구를 보장할 수 없으며 실제 청구액은 제공자 대시보드가 기준입니다. `provider_charge_krw=null`은 청구액 미확정입니다. 0.28에서 관리자 일/월/사용자 로컬 전송 한도·중지·원장 조회·예상량·요청 속도 제한을 추가했습니다. 접수 전에 부족한 예정량을 거절하고 매 조각 예약 직전에 다시 검사합니다. 전체 작업 금액 예약/정산 엔진은 아직 없으며 유료 확장 전 구현이 필요합니다. [운영 한도 안내](operations.md), [공식 가격 안내](https://developers.cloudflare.com/workers-ai/platform/pricing/).

## 검증 범위

백엔드 83개, 프런트엔드 25개, Rules 9개, SDK+Emulator 통합 1개(총 118개)와 TypeScript/Vite 빌드. 실제 브라우저 업로드→Cloudflare 호출→실제 Firestore·파일 저장→화면 전사문, 독립 SDK의 소유권·해시·인증 차단을 확인했습니다. 긴 파일의 다중 조각은 오프라인 전송 대역으로 테스트했으며 실제 긴 녹음의 정확도/성능은 측정하지 않았습니다.

모델: `@cf/openai/whisper-large-v3-turbo`, language ko, task transcribe, vad_filter false. 서버가 고정한 Cloudflare REST 주소에만 토큰을 보내고 redirect는 따르지 않습니다. [모델 공식 문서](https://developers.cloudflare.com/workers-ai/models/whisper-large-v3-turbo/).
