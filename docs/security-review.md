# 보안 보완·App Check 검토 (F6)

2026-12-04 기준 원래 명세 6.5/18.3과 현재 서버를 대조했습니다. 운영 보안 승인서나 학생 자료 처리 적합성 판정은 아닙니다.

## 현재 코드와 검증

- 인증은 Firebase ID Token 검증·Google 제공자/이메일 확인·계정 승인·서버 users 문서 역할을 사용합니다. 브라우저 역할이나 관리자라는 이유만으로 다른 사람의 프로젝트를 조회하지 않습니다. `security/auth.py`, `services/firebase.py`, 프로젝트/수정/보존/SDK Emulator 테스트에서 확인합니다.
- Admin SDK는 Rules를 우회하므로 프로젝트별 서버 소유/공유 검사와 Rules의 브라우저 직접 쓰기 차단을 함께 유지합니다. 관리자 승격 HTTP API를 만들지 않습니다. 신규 접근 기록도 현재 승인된 본인/관리자 범위를 별도로 검사합니다.
- CORS는 명시한 로컬 출처만, 민감 응답은 no-store/nosniff, 사용자/기능별 속도·자료 크기·디스크·ASR 전송 한도를 적용합니다. 무제한 공개 업로드나 실제 학생 자료 처리는 허용하지 않습니다.
- 실제 키는 서버 `.env`/승인된 비밀 저장소, 브라우저에는 Firebase 공개 웹 설정만 사용합니다. 설정 검증 오류에도 입력값을 숨기며 비밀값·음성·로컬 DB는 Git에서 제외합니다.
- 접근 기록의 최소 필드·별도 로컬 저장·보존·장애/현재 권한·확인 한계는 `access-audit.md`에 정의하고 합성/Emulator로 검증했습니다. 실제 수집 설정은 꺼짐을 유지합니다.

HTTPS 운영 도메인, GCS/Tasks·최소 권한 Cloud Run 서비스 계정·Secret Manager 실제 권한, 중앙 로그/백업·키 이관·서비스 복구와 연구 자료 물리 삭제 실행은 기존 F1/F4/E3/E4의 별도 검증 범위입니다. 로컬 개발 서버와 코드의 존재를 해당 운영 설정의 완료로 보지 않습니다.

## App Check 적용 가능성

Firebase 공식 문서에 따르면 App Check는 앱/장치의 정당성을 확인하며 사용자 인증을 보완합니다. 기존 Google 로그인, 승인·프로젝트 권한과 함께 사용해야 합니다. 모든 악용을 없애는 장치는 아닙니다. [App Check 개요](https://firebase.google.com/docs/app-check)

현재 FastAPI는 사용자 정의 백엔드이므로 브라우저의 App Check 토큰 전달과 서버 검증을 양쪽에 연결할 수 있습니다. 공식 Python 예시는 `X-Firebase-AppCheck` 헤더를 `firebase_admin.app_check.verify_token()`으로 검증하고 실패 요청을 거절합니다. 프로젝트의 Admin SDK가 이미 있지만, 사용자 ID Token을 이 토큰 대신 사용하지 않습니다. [사용자 정의 백엔드 검증](https://firebase.google.com/docs/app-check/custom-resource-backend)

웹 reCAPTCHA Enterprise 제공자는 Firebase 앱 등록·공개 사이트 키·허용 도메인과 브라우저 SDK 구성이 필요합니다. 정상 사용자를 막지 않도록 먼저 요청 지표와 영향 범위를 확인한 뒤 적용해야 합니다. localhost/CI에는 별도 디버그 제공자 절차가 필요합니다. 디버그 토큰도 비밀로 취급해야 합니다. [웹 제공자 설정·도입 순서](https://firebase.google.com/docs/app-check/web/recaptcha-enterprise-provider)

현재는 등록/키/도메인·제공자 할당량·기존 로그인/Emulator 영향·브라우저의 추가 외부 처리와 개인정보 조건을 승인된 범위로 확인하지 않았습니다. 따라서 프런트엔드 제공자 초기화·추가 헤더 전송·백엔드 강제 검증·Firebase 콘솔 enforcement를 활성화하지 않았으며 미설정으로 표시합니다. 실제 자원/보안 정책을 바꾸지 않고 **도입 가능성 검토**라는 원래 요구사항을 이 문서로 충족합니다. 실제 도입은 기존 E4 승인·설정과 정상/잘못된/누락/만료 토큰·Emulator/로그인/조각 업로드·CORS·사용자 권한 회귀 확인을 거쳐야 합니다.
