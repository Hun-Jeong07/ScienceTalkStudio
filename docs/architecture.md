# 아키텍처

## 목표 구조

브라우저 React/TypeScript → Firebase Google 로그인 → 검증된 ID Token → Cloud Run FastAPI → Firestore 권한·작업 상태 → 비공개 GCS 업로드 세션 → Cloud Tasks 단계별 작업 → 세 독립 ASR 제공자 → 정렬·합의·검증 → 연구자 편집·내보내기.

프런트엔드는 Vercel에 정적으로 배포하고 무거운 처리나 비밀 API 키를 넣지 않습니다. Cloudflare는 Workers AI Whisper REST 제공자로만 사용합니다. D1/R2/Workers 서버, 별도 관계형 DB는 도입하지 않습니다.

## 현재 실행 구조

Vite `127.0.0.1:5173` → 개발 proxy → FastAPI `127.0.0.1:8000` → 개발용 JSON 저장소와 합성 Mock 전사문. 외부 네트워크로 음성을 보내는 코드가 없습니다. Mock의 공개 개발 토큰으로 운영 인증을 대체하지 않습니다.

`app/schemas/models.py`는 공통 타입, `providers`는 제공자 경계, `repositories`는 영속화 경계, `services/export.py`는 출력 책임을 가집니다. 후속 Firebase·GCS 구현은 이 경계를 통해 교체합니다.

## 후속 비동기 작업

사용자 요청은 jobId를 즉시 반환합니다. 검증 → 메타데이터 → 분할 → 제공자별 제출 → 결과 조회 → 정렬 → 검증 단계마다 결과를 저장하고 다음 작업을 예약합니다. Google Operation ID는 저장 후 별도 작업에서 조회합니다. Cloud Tasks HTTP dispatch는 최대 30분이므로 그보다 짧게 단계·조각을 나눕니다. Cloud Run Jobs는 실험상 필요할 때 도입합니다.

중복 전달은 `(jobId, stage, chunkId, provider)` 키와 상태 트랜잭션으로 방지합니다. 유료 호출 직후 타임아웃은 결과 미확정 상태로 기록하며 무조건 재호출하지 않습니다. 내부 작업자는 Firebase 사용자 토큰 대신 서비스 계정 OIDC 및 audience/issuer 검증을 사용합니다.

참고: [Cloud Tasks HTTP 요청 제한](https://docs.cloud.google.com/tasks/docs/reference/rpc/google.cloud.tasks.v2#httprequest), [Google 배치 인식](https://docs.cloud.google.com/speech-to-text/docs/batch-recognize).

## 데이터 원칙

원본 녹음·원본 API 응답·공통 전사·합의 후보·연구자 수정·감사 이력을 분리합니다. 누락된 시간과 confidence는 null 또는 unknown입니다. 샘플만 timestamp_source=mock입니다. 모델 합의와 인간 확인은 별도 상태입니다.
