# Firebase 연결 대기

현재 앱은 Firebase SDK를 호출하지 않습니다. `firestore.rules`는 모든 클라이언트 접근을 거부하는 준비용 파일입니다. 기존 Firebase 프로젝트에 아직 배포하지 마세요.

Phase 2에서 Firebase ID Token 서버 검증, pending/researcher/admin 역할, 소유권/공유 권한, Emulator 권한 테스트를 함께 구현합니다. Admin SDK는 Rules를 우회하므로 서버 권한 검사도 필수입니다.
