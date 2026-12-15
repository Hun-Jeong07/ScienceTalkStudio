# 운영 배포 기록

2026-12-06에 0.41.0을 정식 서비스 경계로 배포했다.

## 주소와 프로젝트

- 웹: https://sciencetalk-studio.vercel.app
- API: https://sciencetalk-api-6685304199.asia-northeast3.run.app
- Firebase Auth/Firestore: `sciencetalk-studio` · Spark 유지
- Google Cloud 런타임: `sciencetalk-runtime-516907` · `asia-northeast3`

## 배포된 경계

- Cloud Run `sciencetalk-api`: 2 CPU, 2 GiB, 동시 요청 8, 최소 0·최대 3 인스턴스
- 비공개 GCS `sciencetalk-runtime-516907-private-audio`: 균일 액세스, 공개 액세스 방지, Vercel 업로드 CORS만 허용
- Cloud Tasks `sciencetalk-asr`: 동시 2, 초당 1, 최대 5회 재시도
- Secret Manager: Cloudflare 계정 ID/토큰과 OpenRouter 키. 프런트/Vercel에는 저장하지 않음
- Cloud Run 연결 서비스 계정은 지정 버킷·큐·Speech-to-Text·Firebase Firestore·Authentication Viewer·지정 Secret에 필요한 권한만 사용
- Cloud Tasks OIDC 호출 계정은 Cloud Run invoker만 사용

## 확인 결과

- Cloud Run 리비전 `sciencetalk-api-00001-8ps` Ready
- `/health` 200: `0.41.0`, `firebase`, `multi`
- Vercel 출처 preflight 200, 다른 임의 출처는 허용하지 않음
- 인증 없는 `/api/v1/projects` 요청 401
- Vercel 운영 배포 Ready, 공개 주소 200
- 운영 JS 번들에 Cloud Run/Firebase 설정 포함, localhost API 주소 없음
- Firebase Authentication 승인 도메인에 `sciencetalk-studio.vercel.app` 등록
- 프런트 빌드·399개 테스트, 백엔드 616개 테스트 통과(1개 선택적 테스트 제외)

2026-12-06 로그인 점검에서 교차 프로젝트 서비스 계정에 `firebaseauth.users.get`이 없어 `check_revoked=True` 검증이 401로 잘못 보이는 문제를 확인했다. Firebase 프로젝트에 읽기 전용 `roles/firebaseauth.viewer`를 추가하고, 권한·인증 서비스 장애는 세션 만료가 아닌 503으로 반환하도록 회귀 방어를 추가했다.

같은 날 화면도 401·5xx·네트워크 실패를 분리했다. 실제 401은 `Google로 다시 로그인`, 일시적인 서버/네트워크 문제는 현재 Firebase 세션을 보존한 채 `연결 다시 확인`을 제공한다.

추가 운영 점검에서 교차 프로젝트의 폐기 여부 조회가 계속 503을 반환하는 것을 확인했다. 강화된 `check_revoked=True`를 먼저 시도하되 `firebaseauth.users.get` 권한 오류에 한해서 Firebase의 표준 오프라인 ID Token 검증으로 자동 전환한다. 서명·발급자·대상 프로젝트·만료·Google 제공자·이메일 검증은 그대로 적용되며, 폐기 반영만 현재 토큰의 최대 수명(약 1시간)까지 늦어질 수 있다. 권한이 정상화되면 별도 배포 없이 강화 검증이 자동 사용된다.

## 아직 별도 확인할 항목

- 실제 학생 녹음은 배포 인수에 사용하지 않았다.
- 합성 또는 승인된 비학생 짧은 음성으로 업로드 → Cloud Tasks → Cloudflare·Google → CLOVA 선택 업로드 → 합의 → 저장·내보내기 전체 운영 흐름을 확인한다.
- OpenRouter는 신규 실행에서 호출하지 않는다. 기존 OpenRouter 결과·실행 기록은 삭제하지 않고 읽기 호환으로 보존한다.
- 제공자 사용량과 개인 Google Cloud 결제 비용을 모니터링한다. Firebase 프로젝트는 Spark에서 변경하지 않았다.
