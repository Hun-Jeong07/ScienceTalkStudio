# 외부 ASR 공식 문서 검토

확인일: 2026-12-15. Cloudflare 단독 경로와 `ASR_MODE=multi`의 Cloudflare·Google 런타임 어댑터가 구현되어 있습니다. OpenRouter 어댑터는 과거 결과·계약 호환을 위해 남아 있지만 신규 live 실행에서는 비활성화됩니다. Cloudflare는 합성 한국어 음성 실제 호출 1회와 결과 저장을 확인했지만 Google의 실제 계정 성공은 확인되지 않았습니다. 아래 오프라인 계약 테스트는 실제 제공자 연결을 보증하지 않습니다. 이 문서 갱신 중 외부 ASR 호출·학생 음성 전송·유료 호출은 하지 않았습니다. 단독 Cloudflare 경로의 설정·복구 한계는 `cloudflare-live.md`에 있습니다.

## Cloudflare Workers AI

선택 모델은 `@cf/openai/whisper-large-v3-turbo`. 공식 REST 경로는 `/client/v4/accounts/{account_id}/ai/run/{model}`입니다. [모델 문서](https://developers.cloudflare.com/workers-ai/models/whisper-large-v3-turbo/)의 language·task와 segments/VTT 응답, [REST 안내](https://developers.cloudflare.com/workers-ai/get-started/rest-api/)를 적용했습니다. 합성 한국어 음성 약 9.8초를 실제 전사해 text와 세그먼트 2개를 확인했습니다.

[입력 스키마](https://developers.cloudflare.com/workers-ai/models/whisper-large-v3-turbo/schema-input.json)의 base64 audio·language·task·vad_filter와 [출력 스키마](https://developers.cloudflare.com/workers-ai/models/whisper-large-v3-turbo/schema-output.json)의 text·segments를 어댑터 계약에 적용했습니다. 실제 경로는 FFmpeg 30초 WAV 조각·중첩 0·원본 오프셋을 사용합니다. Workers 배포 구조는 채택하지 않습니다.

**미검증**: 긴 실제 녹음의 정확도·성능, 시간 정보 정밀도, 화자/겹침·분할 경계 인식, 학생 데이터 처리 조건. 내부 2MiB 조각 제한을 공식 제공자 최대치로 설명하지 않습니다. 긴 파일 다중 분할은 오프라인 전송 대역으로만 검증했습니다.

## Google Speech-to-Text V2

현재 다중 제공자 경로는 V2 동기 `recognize` endpoint에 30초 WAV 조각을 전송하고, Cloud Run 서비스 계정의 ADC 토큰을 사용합니다. 설정은 `GOOGLE_CLOUD_PROJECT`와 `GOOGLE_CLOUD_LOCATION`이며 JSON 서비스 계정 키는 사용하지 않습니다. 요청은 `ko-KR`, `long` 모델, 단어 시간과 화자 분리 설정을 포함합니다.

운영 성공에는 선택한 프로젝트에서 Speech-to-Text API 활성화, Cloud Run 서비스 계정의 해당 프로젝트 접근 권한, 해당 리전·모델 조합 지원이 필요합니다. **실제 Google 계정의 호출·권한·응답은 검증되지 않았습니다.** 옛 BatchRecognize 설계 설명은 현재 동기 Recognize 런타임의 동작 설명이 아닙니다.

## OpenRouter Qwen

[모델 페이지](https://openrouter.ai/qwen/qwen3-asr-1.7b)에서 `qwen/qwen3-asr-1.7b` 식별자를 확인했습니다. [전용 STT API](https://openrouter.ai/docs/guides/overview/multimodal/stt)는 `POST /api/v1/audio/transcriptions`, JSON의 model과 base64 input_audio.data / format 구조를 설명합니다. 일반 채팅 오디오 endpoint와 혼용하지 않습니다.

API는 verbose_json 및 timestamp_granularities 옵션을 설명하지만 모델·제공자별 지원을 실제 호출로 확인하지 않았습니다. 시간 반환을 보장하지 않습니다. 응답이 텍스트만 있으면 chunk/unknown으로 표현하고 정밀 시간을 만들어내지 않습니다.

요청에 provider.zdr=true, data_collection=deny를 명시했습니다. 실제 계정·라우팅 조합의 적용은 별도 확인이 필요합니다. STT 문서상 order/only/ignore 제한이 있으므로 특정 제공자 고정이 검증됐다고 주장하지 않습니다. 타임아웃과 전송 오류는 미확정으로 표시하고 자동 재호출하지 않습니다.

신규 `ASR_MODE=multi` 실행에서는 OpenRouter를 호출하지 않고 `SKIPPED/PROVIDER_DISABLED`로 기록합니다. `OPENROUTER_API_KEY`와 이 어댑터는 과거 실행 원문·계약 테스트를 보존하기 위해 남겨 둔 것입니다. **실제 계정의 인증·크레딧·라우팅·타임스탬프 반환은 검증되지 않았습니다.** 모델 설명의 타임스탬프 지원을 API 반환 증거로 간주하지 않습니다.

## 오류 확인

실행 화면은 각 제공자의 `error_code`를 표시합니다. `GOOGLE_ADC_UNAVAILABLE`은 Google ADC 토큰 확보 실패, `AUTH`는 HTTP 401/403, `RATE_LIMIT`은 429, `REQUEST_REJECTED`는 기타 4xx, `UPSTREAM`은 5xx 응답입니다. 응답 본문·키는 화면에 노출하지 않습니다. `RESULT_UNCONFIRMED`는 접수 여부가 불명확하므로 자동 재호출하지 않습니다.
