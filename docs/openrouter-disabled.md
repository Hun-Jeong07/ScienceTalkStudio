# OpenRouter 신규 전사 비활성화

현재 신규 실제 전사는 **Cloudflare Whisper + Google STT V2** 두 제공자만 실행합니다.

- `POST /api/v1/projects/{project_id}/jobs/{job_id}/runs/multi`는 기존 경로를 유지합니다.
- 새 클라이언트는 `consent: "two_asr_authorized_non_student"`를 보냅니다.
- 과거 클라이언트의 `three_asr_authorized_non_student`도 계약 호환을 위해 수락하지만 OpenRouter를 호출하지 않습니다.
- 새 실행 문서에는 `providers.openrouter.status = "SKIPPED"`, `error_code = "PROVIDER_DISABLED"`가 기록됩니다.
- `SKIPPED`는 실패가 아니므로 Cloudflare·Google이 모두 성공하면 실행 상태는 `SUCCEEDED`입니다.
- 기존 OpenRouter 성공·실패 실행과 원문 결과는 삭제하거나 다시 계산하지 않습니다. 과거 결과의 비교·내보내기는 계속 읽을 수 있습니다.
- OpenRouter 어댑터와 `ProviderKey`는 오프라인 계약·과거 결과 호환을 위해 남아 있지만, 신규 live dispatch에서 호출되면 `PROVIDER_DISABLED`로 차단됩니다.

CLOVA Note XLSX는 실제 전사 호출이 아니라 검토 화면에서 별도 가져오는 불변 제공자 결과입니다. 따라서 신규 실제 실행의 비교 대상은 Cloudflare·Google이며, 연구자가 동일 녹음의 CLOVA 결과를 업로드하면 세 결과를 발화 단위로 비교합니다.

실제 외부 ASR 호출·학생 음성 전송은 이 변경의 테스트에서 수행하지 않았습니다.
