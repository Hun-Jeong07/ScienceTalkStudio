# 외부 ASR 공식 문서 검토

확인일: 2026-11-25. **Cloudflare 실제 연결 완료**, Google/OpenRouter는 오프라인 계약 검증까지만 완료했습니다. Workers Free에서 합성 한국어 음성 실제 호출 1회와 결과 저장을 확인했습니다. 요금제 변경·유료 호출은 수행하지 않았습니다. 설정·복구 한계는 `cloudflare-live.md`에 있습니다.

## Cloudflare Workers AI

선택 모델은 `@cf/openai/whisper-large-v3-turbo`. 공식 REST 경로는 `/client/v4/accounts/{account_id}/ai/run/{model}`입니다. [모델 문서](https://developers.cloudflare.com/workers-ai/models/whisper-large-v3-turbo/)의 language·task와 segments/VTT 응답, [REST 안내](https://developers.cloudflare.com/workers-ai/get-started/rest-api/)를 적용했습니다. 합성 한국어 음성 약 9.8초를 실제 전사해 text와 세그먼트 2개를 확인했습니다.

[입력 스키마](https://developers.cloudflare.com/workers-ai/models/whisper-large-v3-turbo/schema-input.json)의 base64 audio·language·task·vad_filter와 [출력 스키마](https://developers.cloudflare.com/workers-ai/models/whisper-large-v3-turbo/schema-output.json)의 text·segments를 어댑터 계약에 적용했습니다. 실제 경로는 FFmpeg 30초 WAV 조각·중첩 0·원본 오프셋을 사용합니다. Workers 배포 구조는 채택하지 않습니다.

**미검증**: 긴 실제 녹음의 정확도·성능, 시간 정보 정밀도, 화자/겹침·분할 경계 인식, 학생 데이터 처리 조건. 내부 2MiB 조각 제한을 공식 제공자 최대치로 설명하지 않습니다. 긴 파일 다중 분할은 오프라인 전송 대역으로만 검증했습니다.

## Google Speech-to-Text V2

[BatchRecognize](https://docs.cloud.google.com/speech-to-text/docs/batch-recognize)는 GCS URI 입력, Operation 반환 후 조회 방식입니다. [제한](https://docs.cloud.google.com/speech-to-text/docs/quotas)에 파일당 최대 8시간이 명시되어 있습니다. 문서의 요청당 파일 수는 변경 예정 경고가 있으므로 한 파일/작업을 기본 설계로 잡습니다.

Dynamic Batch를 검토하되 한국어 `ko-KR`, 모델, 리전, 단어 시간, 화자 분리가 모두 함께 지원되는 조합은 아직 확정하지 않았습니다. ADC/연결 서비스 계정을 사용하고 JSON 비밀키는 만들지 않습니다. 작업 완료까지 HTTP 요청을 유지하지 않습니다.

[V2 REST 명세](https://docs.cloud.google.com/speech-to-text/docs/reference/rest/v2/projects.locations.recognizers/batchRecognize)에 따라 단일 GCS 파일·inlineResponseConfig·DYNAMIC_BATCHING 제출과 Operation 조회를 분리했습니다. 모의 응답으로 inlineResult 변환을 검증했습니다. 어댑터는 호출자가 제공하는 토큰을 받으며 실제 ADC 토큰 발급·GCS·실행 작업자에는 연결하지 않았습니다.

**미검증**: 기존 프로젝트 API 활성화·권한·리전, 선택 모델의 Dynamic Batch 기능 조합, 실제 결과 변환·실패 복구.

## OpenRouter Qwen

[모델 페이지](https://openrouter.ai/qwen/qwen3-asr-1.7b)에서 `qwen/qwen3-asr-1.7b` 식별자를 확인했습니다. [전용 STT API](https://openrouter.ai/docs/guides/overview/multimodal/stt)는 `POST /api/v1/audio/transcriptions`, JSON의 model과 base64 input_audio.data / format 구조를 설명합니다. 일반 채팅 오디오 endpoint와 혼용하지 않습니다.

API는 verbose_json 및 timestamp_granularities 옵션을 설명하지만 모델·제공자별 지원을 실제 호출로 확인하지 않았습니다. 시간 반환을 보장하지 않습니다. 응답이 텍스트만 있으면 chunk/unknown으로 표현하고 정밀 시간을 만들어내지 않습니다.

요청에 provider.zdr=true, data_collection=deny를 명시했습니다. 실제 계정·라우팅 조합의 적용은 별도 확인이 필요합니다. STT 문서상 order/only/ignore 제한이 있으므로 특정 제공자 고정이 검증됐다고 주장하지 않습니다. 타임아웃과 전송 오류는 미확정으로 표시하고 자동 재호출하지 않습니다.

**미검증**: Qwen 조합의 최대 파일·길이, verbose timestamps 실반환, 제공자별 데이터 처리·보관·지역·라우팅, 오류와 과금. 모델 설명의 타임스탬프 지원을 API 반환 증거로 간주하지 않습니다.
