# Phase 2 Firebase 연결 안내

## 현재 확인한 프로젝트

2026-11-25 사용자 승인에 따라 **ScienceTalk Studio / `sciencetalk-studio` / Spark**에 다음 설정을 적용했습니다.

- 웹 앱: `ScienceTalk Studio Web` 등록, 공개 설정은 Git에서 제외되는 `frontend/.env.local`에 저장
- Authentication: Google만 활성화, 공개 이름 `ScienceTalk Studio`, 기존 `localhost` 승인 도메인 확인
- Firestore: Standard 기본 데이터베이스, 서울 `asia-northeast3`, 프로덕션 잠금 모드로 생성
- Rules: 저장소의 `firebase/firestore.rules` 게시 완료. 승인된 소유·공유 사용자만 읽고 브라우저 쓰기는 거부
- 로컬 환경 파일: Firebase 모드로 설정, ASR은 Mock 유지
- 결제: Spark 무료 요금제 유지. Hosting·버킷·큐·VM·Cloud Run·유료 ASR 변경 없음
- 로컬 ADC: 공식 Google Cloud CLI 594.0.1을 통한 사용자 OAuth 인증 완료, 프로젝트 `sciencetalk-studio` 지정
- 최초 관리자: 이메일 검증된 본인 Google 계정의 UID를 Admin SDK로 확인한 뒤 CLI로 지정 완료
- 실제 저장: 브라우저에서 `Firebase 연결 확인` 프로젝트 생성·수정, Firestore revision 2, 서버 재시작 후 로그인·프로젝트 복원 확인

## 승인된 연결 범위

1. 기존 `sciencetalk-studio`에 웹 앱 `ScienceTalk Studio Web` 등록. Hosting·Analytics 추가 없음.
2. Authentication 시작, Google 로그인 활성화, 지원 이메일은 사용자가 확인한 본인 계정. 로컬 개발 도메인 `localhost`를 허용하고 실제 로그인은 `http://localhost:5173`에서 검증.
3. Firestore Standard / Native 모드의 기본 데이터베이스 생성. 위치는 서울 `asia-northeast3`으로 확정.
4. `firebase/firestore.rules`의 승인·소유권·공유 읽기 정책 적용. 브라우저 직접 쓰기는 모두 거부하며 변경은 서버만 처리.
5. 로컬 ADC 로그인과 서버 설정. 본인 계정으로 최초 로그인한 후 확인된 Firebase UID를 서버 운영자가 관리자에 지정.

요금제 업그레이드, 유료 API, Cloud Run 배포, 버킷/큐/서비스 계정 키 생성은 이 변경안에 포함되지 않습니다. Spark도 사용 한도가 있으므로 실제 사용량 조건을 별도 확인합니다.

## 로컬 설정

기존 파일이 없다면 각 `.env.example`을 복사합니다. 기존 `.env`는 덮어쓰지 않습니다.

backend/.env:

```dotenv
AUTH_MODE=firebase
FIREBASE_PROJECT_ID=sciencetalk-studio
ASR_MODE=mock
FIREBASE_AUTH_EMULATOR_HOST=
FIRESTORE_EMULATOR_HOST=
BOOTSTRAP_ADMIN_UIDS=[]
```

frontend/.env.local:

```dotenv
VITE_AUTH_MODE=firebase
VITE_API_BASE_URL=
VITE_FIREBASE_PROJECT_ID=sciencetalk-studio
VITE_FIREBASE_API_KEY=<Firebase 웹 앱의 공개 설정>
VITE_FIREBASE_AUTH_DOMAIN=<Firebase 웹 앱의 공개 설정>
VITE_FIREBASE_APP_ID=<Firebase 웹 앱의 공개 설정>
VITE_FIREBASE_AUTH_EMULATOR_URL=
```

웹 설정은 Firebase 콘솔의 프로젝트 설정 → 일반 → 내 앱에서 확인해 로컬 파일에 넣습니다. ASR 서버 비밀키는 VITE_ 변수에 넣지 않습니다. 프로젝트 ID만으로 로그인 설정이 완료되지는 않습니다.

실제 서버는 Firebase Admin SDK의 ADC를 사용합니다. Google Cloud CLI가 설치되고 사용자가 로그인 흐름을 완료하면 로컬에서 `gcloud auth application-default login`을 사용합니다. 서버 자격 증명이 없으면 실행/접근 오류로 처리하며 Mock으로 넘어가지 않습니다. JSON 서비스 계정 비밀키는 만들지 않습니다.

이 PC에는 공식 배포 파일과 SHA-256을 대조한 CLI를 작업 폴더에 풀었습니다. 전역 PATH를 바꾸지 않았습니다. 프로젝트 루트에서 다음처럼 실행할 수 있습니다.

```powershell
& '..\..\work\google-cloud-cli\google-cloud-sdk\bin\gcloud.cmd' auth application-default login --project=sciencetalk-studio --scopes=openid,https://www.googleapis.com/auth/userinfo.email,https://www.googleapis.com/auth/cloud-platform
```

OAuth 동의는 Google Auth Library에 현재 계정의 IAM 범위 내 Cloud 접근을 허용합니다. 인증 코드는 채팅이나 Git에 남기지 않습니다. ADC는 표준 사용자 자격 증명 위치에 저장되며, 결제 계정 연결이나 요금제 변경을 수행하지 않습니다. 인증 뒤 개발 서버 두 개를 재시작하고 `http://localhost:5173`을 사용하세요.

인증 화면에서는 Cloud 데이터 접근 항목까지 선택해야 합니다. 이메일 정보만 동의하면 ADC의 Cloud 범위가 누락되어 연결되지 않습니다. 이 PC에서는 필요한 범위를 포함한 ADC 저장과 실제 API·Firestore 접근을 검증했습니다. quota project 지정은 API 사용량 귀속 프로젝트 설정이며 Spark 요금제 업그레이드가 아닙니다.

## 최초 관리자

검증된 Google 로그인의 UID만 신뢰합니다. 클라이언트가 보낸 role/admin/approved 값은 권한 근거로 쓰지 않습니다.

사용자가 아직 users 문서에 생성되기 전이면 서버 환경변수 `BOOTSTRAP_ADMIN_UIDS`에 확인된 UID를 지정해 첫 프로필 생성 시에만 관리자로 만들 수 있습니다. 이미 승인 대기 프로필이 있다면 서버 운영자 권한으로 아래 명령을 실행합니다.

```powershell
cd backend
..\.venv\Scripts\python.exe -m app.cli bootstrap-admin --uid <콘솔에서 확인한 본인 UID>
```

이 명령은 명시된 Firebase/Emulator 모드와 ADC/로컬 자격을 사용하고, 이미 로그인해 생성된 프로필만 변경합니다. HTTP로 관리자 권한을 만들거나 일반 사용자가 자신을 승인하는 API는 없습니다. 사용자 승인 화면은 연구자·협업자·승인 대기 상태만 변경합니다. 관리자 계정의 승격/강등은 이 화면에서 처리하지 않습니다.

## 검증 결과

- Emulator: 실제 웹 SDK Google 팝업, 서버 ID Token 검증, 승인 대기, 운영자 초기 관리자 명령, Firestore 프로젝트 저장과 브라우저 새로고침 복원 확인.
- 자동 테스트: 승인·철회, 프로젝트 격리, 공유 추가/해제, revision 충돌, Rules 역할 상승 차단 검증.
- 실제 `sciencetalk-studio`: 웹 앱·Google 제공업체·localhost·서울 Firestore·규칙·ADC·Spark 유지 확인.
- 실제 본인 계정: Google 제공업체와 이메일 검증 확인 → 앱 최초 접속 pending → 운영자 CLI의 admin/approved=true 지정 → 관리자 메뉴와 사용자 목록 API 접근 확인.
- 실제 프로젝트: 브라우저 생성·수정 → 독립 Admin SDK 프로세스에서 소유권·공유 없음·revision=2 확인 → API 프로세스 재시작 → 브라우저 로그인과 수정된 프로젝트 복원 확인.
- 부정 접근: 실제 API의 비로그인·Mock 토큰 요청은 각각 HTTP 401, 비로그인 Firestore 직접 읽기는 HTTP 403.
- 다중 실제 Google 계정을 이용한 공유·철회 검증은 하지 않았습니다. 해당 권한 경계는 Emulator 자동 테스트로 검증했습니다.
- 검증용 프로젝트 1개를 본인 소유로 남겼습니다. 학생 데이터와 음성을 사용하지 않았으며, ASR·업로드·운영 배포는 후속 단계입니다.

참고: [Firebase Google 로그인](https://firebase.google.com/docs/auth/web/google-signin), [ID Token 검증](https://firebase.google.com/docs/auth/admin/verify-id-tokens), [Emulator 연결](https://firebase.google.com/docs/emulator-suite/connect_auth), [보안 규칙 테스트](https://firebase.google.com/docs/rules/unit-tests).
