# 아키텍처

## 목표 구조

브라우저 React/TypeScript → Firebase Google 로그인 → 검증된 ID Token → Cloud Run FastAPI → Firestore 권한·작업 상태 → 비공개 GCS 업로드 세션 → Cloud Tasks 단계별 작업 → 세 독립 ASR 제공자 → 정렬·합의·검증 → 연구자 편집·내보내기.

프런트엔드는 Vercel에 정적으로 배포하고 무거운 처리나 비밀 API 키를 넣지 않습니다. Cloudflare는 Workers AI Whisper REST 제공자로만 사용합니다. D1/R2/Workers 서버, 별도 관계형 DB는 도입하지 않습니다.

## 현재 실행 구조

Vite `127.0.0.1:5173` → 개발 proxy → FastAPI `127.0.0.1:8000`. 인증 모드에 따라 Mock JSON 또는 공식 Firebase Auth/Firestore SDK를 선택합니다. Emulator는 로컬 demo- 프로젝트에만 연결하며, 실제 Firebase 모드는 기존 프로젝트 설정과 ADC가 필수입니다. `ASR_MODE=cloudflare`는 Cloudflare 단독 경로이고, `ASR_MODE=multi`는 별도 동의 후 Cloudflare·Google STT V2에 전송합니다. OpenRouter는 ProviderKey·과거 결과 호환만 유지하고 신규 live dispatch에서 비활성화합니다. Google은 ADC를 사용하며 실제 계정 호출 성공은 별도 검증 대상입니다.

Phase 2에서 Google 로그인 → ID Token 검증 → 서버 users 역할 확인 → 승인/프로젝트 소유·공유 권한 검사 → Firestore 트랜잭션 경로를 구현했습니다. 클라이언트 custom claims를 관리자 역할 근거로 쓰지 않습니다. 실제 `sciencetalk-studio`에 웹 앱·Google 인증·서울 Firestore·Rules·로컬 ADC를 연결했습니다. 검증된 본인 계정을 운영자 CLI로 최초 관리자에 지정하고, 브라우저에서 만든 프로젝트의 저장·수정과 서버 재시작 후 복원을 확인했습니다. Google Cloud IAM 역할은 변경하지 않았습니다.

편집기 샘플은 합성 데이터이며 로컬 JSON에 저장합니다. 실제 Cloudflare 결과는 run 하위 segments 수정본과 edits 감사 이력을 Firestore 트랜잭션으로 별도 저장하며 원본은 비공개 디스크에서 해시 확인 후 읽습니다. 실제/샘플 편집 화면을 공통 컴포넌트로 사용하되 API·실행 범위·초안·내보내기는 구분합니다. 상세: `live-review.md`.

Phase 3에서 실제 MP3/WAV 파일은 FastAPI의 인증된 조각 업로드 경로로 받아 서버 비공개 디스크에 저장합니다. 파일 해시와 FFprobe 검사, 디스크 검증 큐·중단 복구·만료 정리를 구현했습니다. 상태와 오디오 메타데이터는 프로젝트 하위 Firestore jobs 문서에 저장합니다. Spark 유지로 Firebase Storage/GCS/Cloud Tasks는 연결하지 않았습니다. READY는 업로드·검증 완료이며 ASR 결과를 뜻하지 않습니다. 상세 계약은 `phase3-uploads.md`를 참조합니다.

Phase 4 모의 실행은 jobs 하위 runs 상태 트랜잭션 → 비공개 디스크 큐 → 모의 제공자별 결과 파일 → 해시·상태 반영 경로입니다. 원본 결과는 덮어쓰지 않고 실패 제공자 재시도는 새 run에서 성공 결과 참조를 상속합니다. 실제 ASR·분할 유틸리티는 이 모의 작업자에서 호출하지 않습니다. 상세 경계는 `phase4-transcription.md`를 참조합니다.

실제 Cloudflare 실행은 같은 runs 저장 경계에서 별도 처리합니다. 원본 해시·승인 확인 → 30초 WAV 추출 → 전송 의도/일일 예약 내구 저장 → Cloudflare REST → 조각 응답 불변 저장 → 최종 결과 해시/상태 반영 순서입니다. 결과가 없는 전송 의도는 UNKNOWN으로 종료하고 자동 재전송하지 않습니다. 구현·복구 한계는 `cloudflare-live.md`를 참조합니다.

`app/schemas/models.py`는 공통 타입, `providers`는 제공자 경계, `repositories`는 영속화 경계, `services/export.py`는 출력 책임을 가집니다. 후속 Firebase·GCS 구현은 이 경계를 통해 교체합니다.

## 후속 비동기 작업

사용자 요청은 jobId를 즉시 반환합니다. 검증 → 메타데이터 → 분할 → 제공자별 제출 → 결과 조회 → 정렬 → 검증 단계마다 결과를 저장하고 다음 작업을 예약합니다. Google Operation ID는 저장 후 별도 작업에서 조회합니다. Cloud Tasks HTTP dispatch는 최대 30분이므로 그보다 짧게 단계·조각을 나눕니다. Cloud Run Jobs는 실험상 필요할 때 도입합니다.

중복 전달은 `(jobId, stage, chunkId, provider)` 키와 상태 트랜잭션으로 방지합니다. 유료 호출 직후 타임아웃은 결과 미확정 상태로 기록하며 무조건 재호출하지 않습니다. 내부 작업자는 Firebase 사용자 토큰 대신 서비스 계정 OIDC 및 audience/issuer 검증을 사용합니다.

참고: [Cloud Tasks HTTP 요청 제한](https://docs.cloud.google.com/tasks/docs/reference/rpc/google.cloud.tasks.v2#httprequest), [Google 배치 인식](https://docs.cloud.google.com/speech-to-text/docs/batch-recognize).

## 데이터 원칙

원본 녹음·원본 API 응답·공통 전사·합의 후보·연구자 수정·감사 이력을 분리합니다. 누락된 시간과 confidence는 null 또는 unknown입니다. 샘플만 timestamp_source=mock입니다. 모델 합의와 인간 확인은 별도 상태입니다.
