# Firebase Phase 2

Google 로그인과 Firestore 저장소, 승인/소유·공유 권한, Rules를 구현하고 로컬 Emulator에서 검증했습니다. 실제 `sciencetalk-studio` 프로젝트에 아직 변경을 적용하지 않았습니다.

프로젝트 루트의 `npm run test:firebase`로 Rules 7개와 백엔드 통합 테스트를 실행합니다. 클라이언트는 본인 프로필과 승인된 멤버 프로젝트만 읽으며 직접 변경은 금지합니다. Admin SDK를 사용하는 API는 자체 권한 검사와 트랜잭션을 적용합니다. 실제 연결 절차는 `docs/firebase-setup.md`를 참조하세요.
