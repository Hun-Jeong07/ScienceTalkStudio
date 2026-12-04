# 정식 서비스 전환 설계

## 사용자에게 보이는 핵심 경로

Firebase 인증 모드의 운영 화면에는 다음 경로만 표시한다.

1. 프로젝트 선택 또는 생성
2. MP3/WAV 업로드
3. Cloudflare Whisper, Google STT V2, OpenRouter Qwen3-ASR 독립 전사
4. 세 원본을 보존한 채 발화 시각 기준으로 정렬하고 동등 가중치로 통합 후보 생성
5. 발화별 `3개 모델 일치`, `2개 모델 일치`, `모두 다름` 표시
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
| 긴 작업 | Cloud Tasks | 업로드 검증과 3개 ASR 실행 재시도·중복 방지 |
| 비밀값 | Secret Manager | Cloudflare/OpenRouter 비밀값. Google API는 서비스 계정 ADC 사용 |

## 현재 코드와 배포 차단선

핵심 편집 UX와 3개 ASR 합의 원본 생성은 구현되어 있다. 다만 현재 Python 저장 계층은 로컬 비공개 디스크를 사용하므로 Cloud Run의 휘발성 파일 시스템에 그대로 배포하면 안 된다. `backend/app/config.py`는 이 실수를 막기 위해 `APP_ENV=production` 기동을 계속 차단한다.

정식 배포 전에 아래 저장 계층 작업이 반드시 끝나야 한다.

- 브라우저 업로드를 비공개 GCS 객체로 완결하고 SHA-256/크기 검증
- Cloud Run 작업자가 필요할 때 GCS 원본을 임시 디스크로 내려받아 FFmpeg 처리
- 제공자별 원문 응답을 생성 조건부 쓰기로 GCS에 불변 저장
- Cloud Tasks OIDC 요청만 받는 내부 작업 엔드포인트와 멱등 작업 이름
- 오디오 재생은 소유권 검사 후 범위 응답 또는 짧은 만료의 서명 URL 사용
- 저장 실패·재시작·중복 작업·사용자 교차 접근 통합 테스트

`deploy/cloud-run/service.template.yaml`은 최종 변수·Secret Manager 연결 형태를 고정한 템플릿일 뿐, 위 차단선이 해제되기 전에는 배포 명령에 사용하지 않는다.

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
