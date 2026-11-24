# 환경 및 계정 점검

**Phase 2 추가 확인:** Firebase 콘솔에서 기존 `sciencetalk-studio`(ScienceTalk Studio, Spark)를 읽기 전용 확인했습니다. 웹 앱/Authentication/Firestore는 아직 초기 설정 전이며 실제 변경은 승인 대기입니다. Node 24와 Java 21로 공식 로컬 Emulator를 실행·검증했습니다. 아래 도구/계정 내용은 Phase 0 당시 기록입니다. 현재 절차는 `docs/firebase-setup.md`를 우선합니다.

확인일: 2026-11-24 (Asia/Seoul).

## 실행 환경

Windows 로컬 Codex 데스크톱에서 PowerShell을 실행하고 실제 파일을 수정했습니다. VS Code 통합 터미널이나 원격 Ubuntu에서 실행 중인 것으로 간주하지 않습니다. VS Code 화면은 조작하지 않았습니다.

현재 프로젝트는 이 문서가 포함된 `outputs/ScienceTalkStudio`입니다. 기존 프로젝트 파일이나 환경변수 파일이 없는 빈 작업 폴더에서 시작했습니다. 기존 파일을 덮어쓰지 않았습니다.

## 도구

- Node.js 24.16.0 / npm 11.13.0 / Git 2.54.0 설치 확인.
- FFmpeg 9.0.1 및 VS Code 실행 파일 확인.
- Python/py 명령은 PATH에서 찾지 못했으나 Codex 번들 Python 3.12.14로 `.venv` 생성 및 테스트 실행.
- gh / Firebase CLI / gcloud / Docker는 PATH에서 찾지 못함. 시스템 전체 미설치라고 단정하지는 않음.
- GitHub 연결 계정과 비공개 저장소 생성 확인. 인증 비밀값을 출력하지 않음.

## 기존 서비스 확인 범위

작업 폴더의 `.env`, `.firebaserc`, `.vercel/project.json`과 확인한 gcloud/configstore 경로에 사용 가능한 프로젝트 설정이 없었습니다. 관련 환경변수는 이름만 검사했고 비밀값을 출력하지 않았습니다. 기존 Firebase/Google Cloud 프로젝트 ID와 ADC는 현재 환경에서 확인하지 못했습니다. 새 클라우드 프로젝트나 VM은 만들지 않았습니다.

Vercel 연결 도구의 `sciencetalk` 프로젝트 읽기 요청은 팀 범위 권한 부족(403)으로 실패했습니다. 프로젝트가 없다는 의미가 아닙니다. 배포 단계에 팀 접근 권한을 확인합니다. 현재 작업을 위해 기존 권한이나 프로젝트를 변경하지 않았습니다.

## 필요한 계정·값과 담당

- **사용자**: 기존 Firebase/Google Cloud 프로젝트 선택, Firebase Google 로그인·승인 도메인 확인, 결제/IRB/외부 전송 승인. 실제 값은 로컬 파일에 입력.
- **사용자**: Cloudflare 계정 ID와 Workers AI 권한 토큰, OpenRouter 한도 설정된 키. 키를 채팅으로 보내지 않습니다.
- **Codex**: 코드·환경변수 예시·검증·가상환경·테스트·Git. 사용자 승인 후 연결 코드와 IAM 최소 권한 설정을 구체화.
- **공동 확인**: GCP location, 비공개 GCS bucket, Cloud Tasks queue/location, 작업자 URL와 서비스 계정, Secret Manager 참조, Vercel 프로젝트/허용 도메인.

backend/.env.example에 `FIREBASE_PROJECT_ID`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `GCS_BUCKET`, `CLOUD_TASKS_QUEUE`, `CLOUD_TASKS_LOCATION`, `WORKER_URL`, `WORKER_SERVICE_ACCOUNT`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `OPENROUTER_API_KEY`를 정의했습니다. 현재 연결되지 않은 준비용 변수입니다.

frontend/.env.example은 `VITE_API_BASE_URL`과 `VITE_FIREBASE_*` 공개 웹 설정만 포함합니다. 로컬에서는 API 주소를 비워 두면 Vite가 FastAPI로 proxy합니다. 별도 배포 시 API 주소와 backend CORS를 함께 설정해야 합니다.

## VS Code에서 확인

1. 파일 → 폴더 열기 → 현재 `outputs/ScienceTalkStudio` 폴더 선택.
2. README.md와 docs/implementation-status.md에서 현재 범위 확인.
3. backend/app/config.py와 두 폴더의 .env.example 확인. 실제 키는 필요한 단계에만 직접 입력.
4. 터미널 → 작업 실행에서 Frontend/Backend 실행. 가상환경 활성화가 막혀도 실행 파일 전체 경로를 사용하는 스크립트는 동작합니다.

로그인이나 API 키 준비 전에도 Mock 기능 전체를 사용할 수 있습니다.
