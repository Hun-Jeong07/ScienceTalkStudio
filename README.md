# ScienceTalk Studio

과학 교실 담화 전사·검토 도구. **Cloudflare 실제 전사 → 원본·구간 듣기 → 편집 → Firestore 수정 저장 → TXT·CSV·JSON 내보내기**를 구현했습니다. 인증·작업·수정본·이력은 실제 Firebase, 원본 음성과 제공자 응답은 서버 비공개 디스크에 보존합니다. Firebase Spark와 Cloudflare Workers Free를 유지하며 Google STT·OpenRouter는 미연결입니다.

## 기능

- 간결한 프로젝트 목록·검색, 제목·메모 수정, 보관·복원, 이메일 공유
- Firebase Google 로그인, 로그인 유지·로그아웃, ID Token 갱신과 서버 검증
- 신규 사용자 승인 대기, 관리자 승인·철회, 연구자/협업자 권한 구분
- Firestore 프로젝트 저장, 서버 소유권 검사, revision 트랜잭션, Security Rules
- MP3/WAV 조각 업로드·동일 원본 이어 올리기·해시/형식/길이 검증
- Firestore 작업 상태·로컬 검증 큐, 서버 재시작 후 상태·원본 복원
- 모의 전사 이력·제공자별 상태·취소, 성공 결과를 보존한 실패 제공자 재시도
- Cloudflare 실제 전사·30초 WAV 분할·원본 시간 오프셋·제공자 응답 보존
- 편집기 원본 재생·파형 확대/축소·드래그 A/B 지정·양쪽 경계 조절·반복 재생
- 실제 재생 시각에 맞춘 현재 발화 강조·전사 목록 자동 따라가기
- 확대 파형의 재생 커서 자동 따라가기·수동 탐색 후 복귀
- 저장 결과의 시간 정렬·문자/어절 투표 후보·누락/중요 표현 필터·비교 JSON
- 전사/화자/검토 상태·발화 시각 자동 저장·원본 시각과 수정 이력 분리
- 발화 분할·이웃 발화 병합·버튼 되돌리기/다시 실행·원문/이력 보존
- 소리 크기 기준 음성 공백 후보·감도·듣기·누락 발화 직접 추가/저장·출처 구분
- 재생 속도 0.5~2배·앞뒤 5초 이동, 정답 전사와 CER/WER 비교
- 합성 전사문 비교·편집·확인·TXT/CSV/JSON 내보내기

GCS·Cloud Tasks·Google STT·OpenRouter 실제 호출·VAD·공식 교육과정 DB·비용 정산·운영 배포는 후속 단계입니다. 모의 실행과 편집기의 기존 전사 샘플은 합성 데이터이며 실제 결과와 별개입니다.

실제 전사는 **음성·작업 → 업로드 완료 항목 → 전사·결과**에서 Cloudflare 전송 확인 후 시작합니다. 완료 결과의 **편집기에서 열기**로 원문과 수정본을 비교하고, 저장/확인 완료 후 저장본을 내보냅니다. 단일 제공자를 AI 합의로 표시하지 않습니다. 설정·한도는 [Cloudflare 연결 안내](docs/cloudflare-live.md), 저장·충돌·내보내기는 [실제 편집 안내](docs/live-review.md)를 참조하세요.

편집기에서 전사문을 누르면 해당 구간을 듣고, **구간 반복**을 켜면 선택한 발화를 반복합니다. 파형 클릭/키보드 탐색으로 위치를 옮기고 **처음부터 재생**으로 원본 전체를 듣습니다. 최초 재생은 인증 후 파일 전체를 받아 해시를 검사하므로 큰 파일은 준비 시간이 필요합니다(최대 100MiB). 파형과 재생은 새 ASR을 호출하지 않습니다. 상세: [음성 재생 안내](docs/audio-playback.md).

파형의 **+/−**로 최대 16배 확대·축소하고 **표시 구간**으로 좌우 이동합니다. **현재 위치를 A/B로** 버튼이나 초 단위 입력으로 원하는 범위를 지정한 뒤 **A/B 반복**을 누릅니다. 최소 0.1초이며, 반복을 끄면 B에서 멈춥니다. 확대와 A/B 지정은 편집기 안에서만 적용되며 원본·전사 시각·Firestore를 변경하지 않습니다.

파형을 **드래그**해 A/B를 만들고 위쪽 **A 손잡이**와 아래쪽 **B 손잡이**를 각각 끌어 조절할 수 있습니다. 놓으면 입력칸에 반영되며 Esc로 취소합니다. 단일 클릭은 위치 이동, 손잡이에 포커스한 뒤 방향키는 경계 미세 조절입니다.

**파형 따라가기**는 기본 켜짐입니다. 확대 상태에서 재생 커서가 표시 범위를 벗어나면 현재 위치 주변으로 이동합니다. 표시 구간을 직접 옮기거나 A/B를 드래그·경계 키보드로 조절하면 꺼집니다. **파형 따라가기** 또는 **재생 위치 보기**로 복귀하며 배율·재생 시각·A/B 값은 유지합니다.

**재생 따라가기**는 현재 발화를 강조하고 목록 안에서 자동 스크롤합니다. 직접 목록을 스크롤하면 따라가기가 꺼지고 버튼으로 다시 켭니다. 편집 중인 발화·초안·페이지 위치는 바꾸지 않습니다. 일시 정지·탐색 후에는 **현재 위치**, 재생 중에는 **재생 중**으로 표시합니다.

실제 편집기는 입력이 1.2초 멈추면 변경 구간을 자동 저장합니다. 오류·충돌은 초안을 유지하고 자동 재시도를 멈춥니다. **자동 저장**을 끄거나 **저장**으로 즉시 처리할 수 있습니다. 발화 시작·종료는 초 단위로 수정하며 원본 시각은 별도 보존합니다. 두 칸을 비우면 시간 미상입니다. 수정 시각은 저장 후 구간 듣기·현재 발화 강조·내보내기에 반영됩니다.

**분할·병합**에서 커서/문자 위치와 시각을 지정해 발화를 나누거나 다음 발화와 합칩니다. 미리보기·화자·연결 문자를 확인한 뒤 저장합니다. 이전 발화와 원본은 이력에 보존되고 새 발화는 **검토 전**으로 시작합니다. 새 목록·재생·TXT/CSV/JSON에 즉시 반영됩니다. 상세: [분할·병합 안내](docs/split-merge.md).

**분할·병합 되돌리기**에서 미리보기를 확인하고 마지막 작업부터 복원합니다. 원래 ID·텍스트·화자·시각·검토 상태를 복원하며 이후 대상 발화를 수정했거나 미저장 초안이 있으면 차단합니다. 되돌리기도 별도 이력으로 저장됩니다. 상세: [되돌리기 안내](docs/undo-structure.md).

**분할·병합 다시 실행**은 되돌린 작업을 순서대로 복원합니다. 대상 발화를 이후 수정하면 차단하며, 새 추가·분할·병합을 하면 이전 다시 실행 목록은 비웁니다. 다시 실행한 작업도 되돌릴 수 있습니다. 상세: [다시 실행 안내](docs/redo-structure.md).

분할·병합 되돌리기/다시 실행은 **버튼으로만** 조작합니다. 사용자 요청으로 앱의 키보드 단축키와 안내를 제거했습니다.

**음성 공백 확인 → 공백 후보 분석**은 기존 원본을 이 PC에서 분석해 소리가 있지만 저장된 전사 시각으로 덮이지 않은 구간을 찾습니다. 감도를 조절하고 후보를 눌러 해당 구간을 듣습니다. 잡음도 포함될 수 있어 발화나 누락 오류를 확정하지 않으며 전사문을 자동 수정하지 않습니다. 분석/듣기는 추가 ASR·Firestore 쓰기 없이 동작합니다. 후보의 **발화 추가**에서 화자·내용·시각을 입력하고 **발화 추가 저장**을 누르면 연구자가 직접 추가한 발화로 Firestore에 저장합니다. 후보가 없어도 **발화 직접 추가**로 입력하며, 추가 되돌리기/다시 실행과 내보내기를 지원합니다. 상세: [누락 발화 추가](docs/manual-addition.md), [음성 공백 확인](docs/audio-coverage.md).


완료한 실행의 **결과 비교**는 저장된 성공 결과만 읽어 시간 정렬·문자/어절 투표 후보와 검토 필터를 제공합니다. 단일 제공자는 비교 근거 부족이며, 후보는 정답이나 자동 수정으로 취급하지 않습니다. **정답 전사와 비교**에서 CER/WER을 계산하고 오류 수·분모를 확인할 수 있습니다. 상세: [결과 비교와 평가](docs/validation.md).

업로드 완료된 작업에서 **모의 전사·결과**를 열어 정상·불일치·부분 실패·전체 실패·미확정 시나리오를 실행할 수 있습니다. 모의 실행은 업로드 음성을 읽지 않으며 외부 ASR 호출은 0회입니다. 원본 응답은 덮어쓰지 않고 SHA-256으로 확인합니다. 자세한 저장 경계와 미구현 범위는 [Phase 4 안내](docs/phase4-transcription.md)를 참조하세요.

## 음성 업로드

**음성·작업**에서 프로젝트와 MP3/WAV를 선택합니다. 사용 허가된 학생 녹음 외 음성만 받습니다. 기본 100MiB·120분이며, 원본은 이 PC에만 저장됩니다. Firebase Storage는 Blaze가 필요해 연결하지 않았습니다. 업로드 완료는 파일 검증 완료이며 전사 완료가 아닙니다. 상세 복구·저장 경계와 API는 [Phase 3 안내](docs/phase3-uploads.md)에 있습니다.

FFmpeg/FFprobe가 서버 PATH에 필요합니다(`ffprobe -version`). 이 PC에는 이미 설치되어 있습니다. 다른 환경에서는 FFmpeg를 설치하거나 `backend/.env`의 `FFPROBE_PATH`에 실행 파일 경로를 지정하세요.

## 실행 (Windows PowerShell)

프로젝트 루트에서 최초 설치:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.lock
.\.venv\Scripts\python.exe -m pip install -e backend --no-deps
npm.cmd --prefix frontend ci
```

이미 준비된 이 작업 폴더는 재설치 없이 아래 두 명령을 각각 터미널에서 실행하면 됩니다.

```powershell
.\scripts\dev.ps1 backend
```

```powershell
.\scripts\dev.ps1 frontend
```

- 화면: http://localhost:5173 (Firebase 승인 도메인)
- API: http://127.0.0.1:8000/health
- API 문서: http://127.0.0.1:8000/docs

환경변수가 없으면 Mock입니다. 이 작업 폴더의 Git 제외 환경 파일에는 실제 Firebase 모드가 설정되어 있어 서버 ADC가 필요합니다. 이 개발 PC의 `.venv`는 Codex 번들 Python 3.12.14로 생성되어 번들 제거 시 재생성이 필요할 수 있습니다.

이 PC의 ADC와 Cloudflare 키 설정은 완료했습니다. `/health`의 `auth_mode=firebase`는 실제 인증, `mode=cloudflare`는 Cloudflare 실제 전사 경로가 켜진 상태입니다. 연결 상태의 Cloudflare '설정됨'은 설정 상태이며 페이지를 열 때마다 외부 호출을 수행하지 않습니다. `ASR_MODE=mock`에서는 모의 실행만 가능합니다.

## 인증 모드

`backend/.env`의 `AUTH_MODE`와 `frontend/.env.local`의 `VITE_AUTH_MODE`를 일치시킵니다. 모드를 변경하면 두 서버를 재시작하세요. 설정 오류를 Mock으로 자동 전환하지 않습니다.

- **mock**: 기존 개발 JSON 저장소와 공개 테스트 세션. 연결 상태 → 테스트 계정에서 연구자·신규 연구자·관리자를 선택해 흐름을 확인합니다. 실제 인증이 아니므로 외부에 공개하지 않습니다.
- **emulator**: 공식 Firebase Auth/Firestore Emulator와 실제 SDK. `demo-` 프로젝트 및 루프백 주소만 허용합니다. 클라우드 자원이나 비밀키가 필요 없습니다.
- **firebase**: 기존 프로젝트의 웹 앱 설정과 로컬 ADC를 사용합니다. 실제 프로젝트 설정·승인 완료 후에만 선택합니다. Mock 토큰은 통하지 않습니다.

실제 연동 준비와 관리자 지정은 [Firebase 설정 안내](docs/firebase-setup.md)를 참조하세요. 실제 비밀값은 `.env`에 직접 입력하고 채팅이나 Git에 넣지 않습니다. Firebase 웹 공개 설정은 ASR 비밀키와 다릅니다.

## Emulator 실행·검증

Node.js 24 LTS와 Java 21이 필요합니다. 프로젝트 루트에서:

```powershell
npm.cmd ci
npm.cmd run test:firebase
```

이 명령은 `demo-sciencetalk`에 Auth/Firestore Emulator를 띄우고 보안 규칙 테스트와 백엔드 SDK 통합 테스트를 실행한 뒤 종료합니다. 테스트는 실제 Firebase를 사용하지 않습니다. CI에서도 동일하게 실행합니다.

직접 브라우저로 검토하려면 세 터미널에서:

```powershell
npm.cmd run emulators
```

```powershell
.\scripts\dev.ps1 backend emulator
```

```powershell
.\scripts\dev.ps1 frontend emulator
```

Emulator의 Google 팝업에는 가짜 이메일과 이름만 입력합니다. 최초 로그인은 승인 대기이며, 관리자는 아래 설정 안내의 로컬 운영자 명령으로 초기 지정합니다. Emulator 데이터를 내보내도록 설정하지 않았으므로 종료 시 사라집니다.

## 일반 테스트

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -q
cd ..\frontend
npm.cmd test
npm.cmd run build
```

일반 pytest에서 Emulator 통합 테스트 1개가 제외되는 것은 정상입니다. `npm run test:firebase`가 별도로 실행합니다.

## 주요 파일

- `frontend/src/features/auth/`: 로그인 상태와 Firebase SDK 연결
- `frontend/src/features/projects/`: 프로젝트 수정·공유
- `frontend/src/features/admin/`: 사용자 승인 화면
- `backend/app/security/`: ID Token, 승인·소유권 검사
- `backend/app/repositories/firestore.py`: 사용자·프로젝트 저장과 트랜잭션
- `firebase/firestore.rules`, `firebase/tests/`: 서버 외 직접 변경 차단과 권한 테스트
- `docs/implementation-status.md`: 검증 결과·한계·다음 단계

원본 전사와 수정 이력은 분리합니다. 학생의 과학적 오류를 정답으로 고치지 않습니다. 운영 배포는 아직 차단되어 있고 실제 학생 자료를 입력하지 않습니다.
