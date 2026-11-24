# ScienceTalk Studio 개발 원칙

- 한국어로 설명하고 실제 코드 작성, 실행, 검증 결과를 구분해 보고한다.
- React + TypeScript + Vite / Python 3.12 FastAPI를 유지한다.
- 목표 운영 구조: Vercel, Firebase Auth, Firestore, Cloud Run, Cloud Tasks, 비공개 GCS.
- Cloudflare는 Whisper REST API 용도로만 사용한다. Workers 백엔드, D1, R2를 추가하지 않는다.
- Google STT V2는 ADC / Cloud Run 서비스 계정 사용. JSON 비밀키를 만들지 않는다.
- 비밀값은 backend/.env와 Secret Manager, 프런트엔드에는 Firebase 공개 설정과 API 주소만 둔다.
- 실제 키, 학생 녹음, 민감 전사문, .env, .venv를 커밋하지 않는다.
- 유료 호출, 클라우드 자원 생성, 기존 서비스 변경, 실제 배포는 사용자 승인 후 진행한다.
- 기존 e2-small VM과 실습 서비스를 변경하지 않는다.
- 인증 정보가 없으면 Mock으로 개발한다. Mock과 실제 연동을 UI와 문서에서 구분한다.
- 학생의 과학적 오류는 전사 오류가 아니다. 추임새, 부정, 수치, 단위를 임의 교정하지 않는다.
- 합의 후보는 정답이 아니다. AI 합의와 연구자 확인을 구분한다.
- 원본 ASR 결과는 불변으로 보존하고 수정본과 이력을 별도로 저장한다.
- 서버의 소유권 검사, revision 충돌, 입력 검증을 유지한다.
- 단계별로 개발한다. Phase 0·1 이후 상태는 docs/implementation-status.md에 기록한다.
- 다음 작업 전 README.md와 docs/implementation-status.md를 먼저 읽는다.
