# ScienceTalk Studio

**과학 교실 담화 연구를 위한 다중 ASR 전사·검토 작업 공간**

현재 버전은 **Phase 0·1 기반 + 로컬 Mock 연구 흐름**입니다. 실제 ASR 서비스나 운영 배포 완료본이 아닙니다. 외부 API 키 없이 시작할 수 있고, 실제 학생 음성을 업로드하거나 전송하지 않습니다.

## 지금 작동하는 기능

- React + TypeScript + Vite 한국어 반응형 화면
- FastAPI `/health`, `/api/v1/me`, 프로젝트 생성·목록·조회 및 검색 UI
- 합성 전사문 6개와 세 Mock 모델 후보 비교
- 화자·텍스트·검토 상태 저장, revision 충돌 감지, 원본 후보와 수정 이력 분리
- 브라우저 임시 초안, 로컬 서버 JSON 영속화, 새로고침 후 복원
- TXT / CSV / JSON 내보내기. JSON은 원본과 수정 이력 포함
- 환경변수 예시, 개발 전용 인증, 운영 Mock 실행 차단, CI 테스트 구성

학생의 과학적 오류는 전사 오류가 아닙니다. 자동 합의는 정답이나 인간 확인을 의미하지 않습니다.

## 아직 연결되지 않은 기능

Google 로그인, 사용자 승인, Firestore, 실제 음성 업로드·재생·파형, GCS, Cloud Tasks, 세 외부 ASR API, ROVER, VAD, 예산 예약·정산, 클라우드 배포는 후속 단계입니다. 화면의 시간·화자·모델 결과는 모두 합성 샘플입니다.

## 로컬 실행 (Windows PowerShell)

Python 3.12 이상, Node.js 22.12 이상 (또는 24 LTS)을 권장합니다. 전역 Python 패키지는 설치하지 않습니다.

프로젝트 루트에서 최초 1회:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.lock
.\.venv\Scripts\python.exe -m pip install -e backend --no-deps
npm.cmd --prefix frontend ci
```

`py`가 없다면 설치된 Python 실행 파일의 전체 경로를 사용합니다. 이번 작업에서는 Codex 번들 Python 3.12.14로 가상환경을 이미 만들었습니다. 해당 번들을 제거하면 가상환경 재생성이 필요할 수 있습니다.

개발 의존성을 pyproject에서 설치하는 대안: ` .\.venv\Scripts\python.exe -m pip install -e './backend[dev]' `

각각 별도 터미널에서 실행:

```powershell
.\scripts\dev.ps1 backend
```

```powershell
.\scripts\dev.ps1 frontend
```

- 웹 화면: http://127.0.0.1:5173
- API 상태: http://127.0.0.1:8000/health
- API 문서: http://127.0.0.1:8000/docs

`backend/.env`가 없어도 Mock으로 실행됩니다. 필요한 경우 `.env.example`을 복사하되 기존 `.env`는 덮어쓰지 마세요. 실제 비밀값은 VS Code에서 직접 입력합니다. `frontend/.env.local`에는 공개 Firebase 웹 설정과 API 주소만 넣습니다. 현재 설정값을 입력해도 실제 서비스가 연결되지는 않습니다.

## 검증

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -q
cd ..\frontend
npm.cmd test
npm.cmd run build
```

## 개발 파일 안내

- `frontend/src/App.tsx`: 프로젝트 화면, 환경 상태, 이용 안내
- `frontend/src/components/TranscriptEditor.tsx`: 후보 비교·수정·초안·다운로드 UI
- `backend/app/main.py`: 개발 API와 접근 검사
- `backend/app/config.py`: pydantic-settings 환경변수 및 실행 보호
- `backend/app/providers/mock_asr.py`: 합성 공통 전사 형식과 장애 시나리오
- `backend/app/repositories/local.py`: 개발용 단일 프로세스 JSON 저장소
- `firebase/firestore.rules`: 아직 사용하지 않는 기본 거부 규칙
- `docs/implementation-status.md`: 완료·Mock·미구현·테스트·다음 작업
- `docs/environment-and-accounts.md`: 설치 상태와 사용자 계정 설정 안내

## 개발 범위와 보안

Mock 토큰은 공개 개발 식별자이며 실서비스 인증이 아닙니다. 서버는 루프백에서만 실행하고 외부에 노출하지 마세요. `APP_ENV=production` 또는 지원하지 않는 ASR 모드를 지정하면 서버가 실행되지 않습니다. Dockerfile은 운영 준비가 끝나기 전 기동을 차단하는 상태입니다.

로컬 JSON 저장소는 Firestore 구현 전 개발 도구입니다. 다중 프로세스·다중 인스턴스, 사용자 간 실제 보안 경계, 내구성 보장, 대용량 연구자료 보관용이 아닙니다. 실제 연구자료를 입력하지 마세요. 개발 데이터는 `backend/.local/`, 임시 초안은 이 브라우저의 localStorage에 남습니다.

프로젝트 폴더를 VS Code의 **파일 → 폴더 열기**에서 열면 됩니다. 터미널 → 작업 실행에서 `ScienceTalk: Backend`와 `ScienceTalk: Frontend`도 사용할 수 있습니다.

실제 운영 전 Firebase 인증·승인, Firestore 트랜잭션과 규칙 테스트, 비공개 GCS, OIDC 작업자, 사용량 제한, 비밀 관리, IRB·보존 정책을 구현·검토합니다. 기존 VM이나 클라우드 설정은 변경하지 않았습니다.
