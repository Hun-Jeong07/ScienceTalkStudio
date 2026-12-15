# 정식 서비스 전환 설계

## 사용자에게 보이는 핵심 경로

Firebase 인증 모드의 운영 화면에는 다음 경로만 표시한다.

1. 프로젝트 선택 또는 생성
2. MP3/WAV 업로드
3. Cloudflare Whisper, Google STT V2 독립 전사 (OpenRouter는 신규 실행 비활성화, 과거 결과 호환)
4. 두 AI 원본과 선택한 CLOVA 원본을 보존한 채 발화 시각 기준으로 정렬하고 통합 후보 생성
5. 발화별 AI 합의 정도, CLOVA 보조 근거, 불일치·정렬 불확실성 표시
6. 발화 클릭 시 해당 음성 구간 재생
7. 모델 후보 선택 또는 직접 수정 후 사용자별 Firestore 저장
8. 화자 이름 더블클릭 시 같은 화자 라벨 전체 변경
9. 편집 중 Enter로 발화 분할, Shift+Enter로 줄바꿈
10. TXT, CSV, JSON 내보내기

과거 연구용 패널과 모의 실행 화면은 코드 회귀 검증을 위해 개발·테스트 모드에만 남고 Firebase 운영 화면에는 노출하지 않는다.

## 운영 경계

| 계층 | 운영 대상 | 책임 |
| --- | --- | --- |
| 웹 | Vercel | React/Vite 정적 앱, Firebase 공개 설정, Cloud Run API 주소 |
| API/작업자 | Google Cloud Run | Firebase ID Token 검증, 업로드 접수, ASR 작업, 검토 API |
| 인증/DB | Firebase Auth + Firestore | Google 로그인, 사용자·프로젝트·실행·수정 이력 격리 |
| 음성/원본 결과 | 비공개 Google Cloud Storage | 원본 MP3/WAV와 불변 ASR 응답 |
| 긴 작업 | Cloud Tasks | 업로드 검증과 2개 AI 실행 재시도·중복 방지 |
| 비밀값 | Secret Manager | Cloudflare 비밀값. OpenRouter 키는 과거 결과 호환용이며 신규 호출하지 않음. Google API는 서비스 계정 ADC 사용 |

## 0.41 운영 경계 구현 상태

다음 코드 경계가 구현되어 `APP_ENV=production`은 필수 설정이 모두 있을 때만 기동한다.

- 브라우저에 Origin이 결합된 GCS resumable session URI를 발급하고 8MiB 조각으로 직접 업로드
- 완성된 비공개 객체의 크기·서버 메타데이터를 확인한 뒤 작업자에서 전체 SHA-256 재검증
- Cloud Run 임시 디스크에 원본을 내려받고 FFprobe/FFmpeg 처리 후 작업공간 제거
- 제공자별 원문/조각 응답을 `ifGenerationMatch=0` 조건으로 GCS에 불변 저장
- 외부 ASR 전송 의도를 GCS에 생성 조건부 기록해 중복 작업 재전송을 보수적으로 차단
- Cloud Tasks REST 접수, 결정적 작업 이름, 30분 dispatch deadline, 서비스 계정 OIDC 검증
- 한 신규 전사 실행의 Cloudflare·Google 파이프라인은 최대 2개 작업자로 병렬 처리한다. 제공자별 분할 조각 순서와 호출 수를 유지하며, OpenRouter는 SKIPPED로 기록한다. 과거 세 제공자 실행 결과는 읽기·비교 호환을 유지한다.
- Firebase 소유권 확인 후 GCS 원본을 인증 스트림으로 재생
- production API에서 핵심 프로젝트·업로드·전사·검토·내부 작업자 경로 외 연구용 API 제외

실제 배포 전 남은 것은 코드 기능이 아니라 **리소스와 정책 확인**이다.

- 비공개 버킷·CORS·수명주기와 Cloud Tasks 큐 생성
- API/작업자/Tasks 호출 서비스 계정의 최소 IAM 적용
- Secret Manager 세 비밀 연결과 Google STT 권한 확인
- Vercel 환경변수·Firebase 승인 도메인·Cloud Run CORS 확정
- 합성/비학생 음성으로 실제 GCS → Tasks → 3-ASR → 검토 E2E 수행
- Cloud Tasks의 최대 30분 요청 안에서 긴 녹음 재시도가 안전한지 부하 시험

세션 URI는 해당 객체에 업로드할 수 있는 비밀 토큰이므로 서버·로그·Firestore에 저장하지 않는다. Cloud Storage 공식 규칙에 따라 조각은 256KiB 배수이며 현재 8MiB를 사용한다. 참고: [resumable uploads](https://docs.cloud.google.com/storage/docs/resumable-uploads), [Cloud Tasks HTTP/OIDC](https://docs.cloud.google.com/tasks/docs/creating-http-target-tasks).

## Vercel 환경변수

Vercel에는 다음 공개 값만 둔다. 서버 비밀값은 절대 `VITE_` 변수로 만들지 않는다.

```text
VITE_AUTH_MODE=firebase
VITE_API_BASE_URL=https://CLOUD_RUN_SERVICE_URL
VITE_FIREBASE_API_KEY=...
VITE_FIREBASE_AUTH_DOMAIN=...
VITE_FIREBASE_PROJECT_ID=sciencetalk-studio
VITE_FIREBASE_STORAGE_BUCKET=...
VITE_FIREBASE_MESSAGING_SENDER_ID=...
VITE_FIREBASE_APP_ID=...
```

## 서비스 계정 최소 권한 방향

- API 서비스 계정: Firestore 접근, 지정 GCS 버킷 객체 접근, 지정 Cloud Tasks 큐 작업 생성, 세 Secret 접근, Speech-to-Text 호출
- Tasks 호출 계정: 지정 Cloud Run 서비스 호출만 허용
- 배포자: Artifact Registry 업로드와 Cloud Run 배포 권한

실제 IAM 역할 부여와 유료 리소스 생성은 별도 승인 후 실행한다.

설정 템플릿은 `deploy/cloud-run/service.template.yaml`, `deploy/gcs-cors.template.json`이며 실제 생성 순서는 `deploy/production-runbook.md`를 따른다.
