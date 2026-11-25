# 개발 상태

업데이트: 2026-11-25. **Cloudflare Whisper 실제 연결·전사·결과 저장 검증 완료. Firebase Spark와 Cloudflare Workers Free 유지. Google STT·OpenRouter 실제 호출은 미연결.**

## Cloudflare 실제 연결 변경과 검증

- 명시적 실제 전사 API·Cloudflare 전송 확인 UI. 서버 키는 Git 제외 환경 파일에만 있고 클라이언트로 반환하지 않음. 실제 Firebase 인증·승인된 소유자만 접수, 공유자 조회·관리자 우회 금지 유지.
- 30초 고정 WAV 분할(중첩 0), 원본 해시·시간 오프셋, 조각 응답과 최종 원본 응답 불변 저장. 진행 상태는 Firestore, 파일은 비공개 서버 디스크. 기존 샘플 편집기에는 자동 연결하지 않음.
- 전송 의도·일일 예약을 먼저 저장. 결과 파일은 복구 시 재사용하고 접수 미확정은 UNKNOWN으로 종료하여 자동 재호출 금지. 기본 UTC 일일 240회/7,200초 한도. 실제 청구액은 null이며 로컬 한도가 청구 보장/공유 계정 전체 사용량은 아님.
- 실제 Cloudflare Workers Free($0) 대시보드를 읽기 전용 확인. Firebase Spark·결제 계정·VM·IAM·배포·다른 클라우드 자원 변경 없음.
- 약 9.8초의 Windows 한국어 TTS 합성 WAV를 브라우저로 업로드하고 실제 호출 1회 성공. '안녕하세요… 물체의 질량은 3kg입니다.' 결과 표시. 실제 전사 세그먼트 2개, Google/OpenRouter SKIPPED 확인.
- 독립 SDK에서 실제 Firestore SUCCEEDED/live·소유자·원본 SHA와 최종 결과 SHA-256 일치 검증. 실제 결과 API의 비로그인·Mock 토큰은 각각 401. 재시작 후 저장된 결과 복원 검증.
- 백엔드 **83개**, 프런트엔드 **25개**, Rules **9개**, Firebase SDK+Emulator 통합 **1개** 통과(총 **118개**), TypeScript/Vite 빌드. 테스트 환경은 실제 HTTP 실행기를 차단하며 키가 있어도 외부 ASR을 호출하지 않음.

긴 음성 분할은 오프라인 전송 테스트까지이며 실제 긴 녹음·인식 정확도·화자 분리·데이터 처리 지역·학생 자료 사용 승인은 미검증입니다. 상세: `cloudflare-live.md`.

## Phase 4 변경과 검증

- 업로드 완료 작업에서 모의 전사·결과를 열고 정상·불일치·부분 실패·전체 실패·시간초과 시나리오 실행. 업로드 음성을 읽지 않는 합성 결과임을 명시.
- 제공자별 상태와 원본 모의 응답, 최신 20개 이력, URL 선택 복원, 취소. 실패 제공자만 새 실행에서 재시도하며 기존 성공은 원래 실행·해시 참조를 유지. 미확정 결과 자동 재호출 차단.
- 실행 상태의 Firestore revision 트랜잭션, 비공개 결과 파일 불변 저장·SHA-256 확인, 디스크 큐·잠금·backoff·재시작 복구. 소유자 실행/공유자 조회와 승인 검사 유지.
- Cloudflare REST, OpenRouter 전용 STT, Google V2 제출·Operation 조회 어댑터의 오프라인 계약 테스트. 기본 외부 HTTP 게이트 닫힘, 런타임 연결 없음. 실제 계정·지역·과금·정책 지원은 미검증.
- 30초·1초 중첩 분할 계획과 FFmpeg 16kHz mono WAV 추출, 원본 오프셋·chunk/unknown 시간 표시 검증. VAD·발화 경계·중첩 병합·ROVER 미구현이며 모의 실행에서 분할 유틸리티를 호출하지 않음.
- 최종 로컬 테스트: 백엔드 **73개**, 프런트엔드 **23개**, Rules **9개**, Firebase SDK+Emulator 통합 **1개** 통과(총 **106개**). TypeScript/Vite 빌드 성공.
- 실제 브라우저: 기존 합성 MP3 작업에서 일부 실패 → 실패 제공자 재시도 → 모두 모의 완료. 서버 재시작·새로고침 후 프로젝트·작업·실행·합성 전사문 복원.
- 독립 SDK로 실제 Firestore의 PARTIAL/SUCCEEDED 두 실행, 소유자·원본 SHA 일치, 기존 성공 2개 보존·재시도 attempts=0, 실패 제공자만 attempts=1 확인. 원본 음성 및 모든 성공 결과 파일 해시 대조 통과.
- 실제 결과 API의 비로그인·Mock 토큰 요청은 각각 HTTP 401. 외부 ASR 호출 0회, 제공자 모의 비용 0원. Firebase 요금제·클라우드 자원·IAM 변경 없음.

세부 범위와 저장 한계: `phase4-transcription.md`. 실제 음성을 인식하는 Phase 4 전체가 완료된 것은 아닙니다.

## Phase 3 변경과 검증

- 음성·작업 화면, 프로젝트별 업로드 목록, 작업 ID와 상태 복원, 짧은 안내와 학생 녹음 외 사용 허가 확인.
- 4MiB 조각 전송, 클라이언트 점진적 SHA-256 계산, 동일 파일 이어 올리기, 요청 ID 중복 방지, 실제 바이트·해시 대조.
- FFprobe로 MP3/WAV 컨테이너·길이·채널·샘플레이트 검사. 로컬 프로토콜/형식 제한·25초 타임아웃.
- Firestore 프로젝트 하위 jobs 문서와 revision 트랜잭션, 디스크 큐·프로세스 간 잠금·재시작 복구, 만료 세션 청소와 작업자 backoff.
- 기본 100MiB/120분/1시간 세션, 디스크 합계 1GiB. 서버 원본은 공개 경로가 없고 인증된 프로젝트 멤버만 접근.
- 테스트: 백엔드 **53개**, 프런트엔드 **18개**, Rules **8개**, Firebase SDK+Emulator 통합 **1개** 통과(총 80개). 프런트엔드 빌드 성공. 백엔드 일반 실행의 Emulator 전용 1개 제외는 별도 통합 실행으로 검증.
- 실제 브라우저: 합성 10분 WAV 19,200,044바이트와 2초 MP3 업로드 완료. 독립 SDK 프로세스가 Firestore READY·소유자·메타데이터와 비공개 디스크 원본 SHA-256 일치를 확인.
- API 서버 재시작과 브라우저 새로고침 후 선택 프로젝트·두 작업 ID·READY 상태·음성 메타데이터 복원 확인.
- 실제 원본 접근 API의 비로그인·Mock 토큰 요청은 각각 HTTP 401. Firebase 콘솔 Spark 무료 요금제 유지 확인.
- Windows 긴 경로 오류 수정 후 업로드·Emulator 재검증. FFprobe는 기존 설치본을 사용했으며 CI에도 FFmpeg 설치 단계를 추가.
- 실제 학생 음성·유료 ASR·GCS·Cloud Tasks·Cloud Run을 사용하지 않았고 결제 요금제/기존 VM/IAM은 변경하지 않음.

범위와 API, 복구·보존 한계는 `phase3-uploads.md`를 참조합니다. READY는 업로드/검증 완료이며 자동 전사 완료가 아닙니다.

## 이번 변경

- 메인 홍보 배너·영문 장식·반복 주의문·중복 통계를 제거하고 프로젝트/작업 중심으로 간소화.
- 전사 편집기 문구 단축. 합성 샘플·음성 없음·저장 오류 등 필요한 상태는 유지.
- Mock / Emulator / Firebase 인증 모드 분리. 설정 오류 시 Mock 자동 전환 없음.
- Firebase Google 팝업 로그인, 세션 유지·로그아웃, ID Token 헤더 전달·1회 갱신.
- Admin SDK의 서명/프로젝트/만료/폐기 검증. 실제 Firebase 모드는 검증된 Google 계정만 허용.
- 신규 사용자는 pending. 서버 저장 역할로 승인·철회 검사, 관리자 승인 화면과 초기 관리자 CLI.
- 프로젝트 생성·조회·수정·보관·복원, 이메일 공유/해제, 서버 소유권 검사와 revision 트랜잭션.
- Firestore 사용자·프로젝트 저장소. 관리자도 소유·공유 범위 밖의 연구 프로젝트를 자동 열람하지 않음.
- Security Rules: 승인된 소유자/공유자만 프로젝트 읽기, 자기 프로필만 읽기, 브라우저 직접 변경과 권한 상승 차단.
- 샘플 원본·수정 이력 분리, UID별 브라우저 초안, TXT/CSV/JSON 내보내기 유지.

## 검증

- 백엔드 일반 테스트: **38개 통과**, Emulator 전용 1개는 별도 실행.
- 프런트엔드: **12개 통과**, TypeScript/Vite 빌드 성공.
- Firebase Rules: **7개 통과**. 비로그인·pending·타인·역할 위조·직접 쓰기·공유 해제·승인 철회 검사.
- 실제 Firebase SDK + Emulator 통합: **1개 통과**. ID Token → 승인 → Firestore 저장/재생성 복원 → 공유·충돌·승인 철회 검사.
- 실제 브라우저: 로컬 Google 팝업 → 합성 계정 로그인 → 승인 대기 → 초기 관리자 지정 → 프로젝트 생성 → 새로고침 후 로그인·프로젝트 복원 확인.
- Mock 브라우저: 신규 연구자 승인 대기, 관리자 승인 화면에서 승인, 연구자 계정으로 복귀 확인.
- `pip check` 정상. 프런트엔드 npm 보고 취약점 0개.
- Firebase CLI의 비사용 Pub/Sub → OpenTelemetry 1.x 전이 의존성에 moderate 3개 패키지 보고가 남음. 앱 런타임에는 포함되지 않으며, API가 다른 메이저 버전으로 강제 교체하지 않았음. gRPC 등 호환 보안 수정은 적용하고 Emulator 재검증 완료.
- CI에 Java 21 / Node 24 기반 Emulator 테스트 작업을 추가. 이 커밋의 원격 실행 결과는 GitHub Actions에서 확인.
- 실제 Firebase 환경 파일을 둔 상태에서 테스트를 재실행해도 외부 인증을 사용하지 않도록 프런트엔드 테스트 환경과 백엔드 테스트 초기화를 격리. 38 + 12 + 7 + 1개 재통과, Firebase 모드 프런트엔드 빌드 성공.

## 실제 외부 연결 상태

사용자 승인으로 `sciencetalk-studio`에 `ScienceTalk Studio Web`을 등록하고 Google 로그인 활성화, 기존 localhost 승인 도메인 확인, Standard 기본 Firestore 서울 `asia-northeast3` 생성, 저장소의 접근 규칙 게시를 완료했습니다. 비로그인 Firestore 읽기는 실제 HTTP 403으로 거부됨을 확인했습니다. Spark 무료 요금제를 유지하며 유료 기능·배포·VM은 변경하지 않았습니다.

실제 웹 공개 설정과 서버 프로젝트 ID는 Git 제외 환경 파일에만 저장했습니다. Google Auth Library의 필요한 Cloud 범위를 포함한 ADC를 표준 로컬 자격 증명 위치에 저장했습니다. 본인 계정의 이메일 검증·Google 제공업체를 Admin SDK로 확인했고, 첫 접속 pending 사용자 문서를 운영자 CLI로 admin/approved=true로 지정했습니다. 관리자 메뉴와 사용자 목록 API 접근을 실제 브라우저에서 확인했습니다.

브라우저에서 `Firebase 연결 확인` 프로젝트를 생성·수정했고, 독립 Admin SDK 프로세스로 실제 Firestore의 소유권 일치·공유 없음·revision=2를 확인했습니다. API 서버 프로세스를 재시작한 뒤 브라우저 새로고침으로 로그인과 수정 내용이 복원됐습니다. 비로그인과 Mock 토큰 API 요청은 모두 HTTP 401로 거부됩니다. 연결 상태 화면의 API/Auth/Firestore는 연결됨이며 ASR은 미연결입니다. 검증용 프로젝트 1개만 본인 소유로 남겼습니다. 세부 안내는 `docs/firebase-setup.md`에 있습니다.

## 보존된 기능

React/TypeScript/Vite, FastAPI, `/health`, OpenAPI, 입력 검증, 명시 CORS, no-store/nosniff, 원발화·공백·과학적 오류 보존, revision 충돌, CSV 수식 방지, 합성 ASR 시나리오와 내보내기는 유지됩니다. 기존 Mock JSON은 users/프로젝트 필드 기본값을 적용해 읽으며 삭제하지 않습니다.

## 한계와 미구현

- 외부 운영 배포는 미완료. production 기동 차단 유지. 현재 실제 Firebase를 사용하는 로컬 개발 서버입니다.
- Google Cloud CLI는 공식 아카이브와 SHA-256 검증 후 작업 폴더에 준비했습니다. ADC 연결 완료. 서비스 계정 JSON 비밀키와 Google Cloud IAM 역할 변경은 없습니다.
- 실제 다중 Google 계정의 공유/철회는 미검증이며 해당 권한은 Emulator 테스트로 확인했습니다.
- GCS·Cloud Tasks·Google STT/OpenRouter 실제 연결·ROVER·VAD·파형·오디오 재생 UI·비용 예약/정산·보존/삭제 정책은 후속 단계. Cloudflare 단독 실제 전사만 연결.
- Spark 유지 범위의 로컬 서버 업로드입니다. 디스크를 다른 서버에 복사하지 않으면 Firestore의 작업 문서만으로 원본을 복원할 수 없습니다. 운영 객체 저장소·백업·데이터 암호화·배포는 미구현입니다.
- 편집기 기존 합성 샘플·수정본은 Firebase 인증 모드에서도 개발 PC 로컬 JSON에 저장. 이번 모의 실행 메타데이터는 Firestore, 원본/정규화 결과 파일은 비공개 디스크이며 편집기와 자동 연동하지 않음.
- 프로젝트 목록 API는 페이지 단위이고 현재 UI 검색은 불러온 프로젝트 범위에서 동작합니다.
- Mock 저장소는 단일 프로세스 개발 전용. Emulator 데이터는 종료 시 삭제되고 실제 Firebase로 복사하지 않습니다.
- 사용자 관리에서 관리자 승격/강등은 불가. 초기 지정은 서버 운영자만 CLI/최초 생성용 UID 허용 목록으로 처리.
- Python 테스트에 Starlette/httpx 전환 deprecation 경고 1개. 기능 실패 아님.
- Docker 빌드와 실제 클라우드 비용/성능은 검증하지 않았습니다.

## 다음 단계

1. Phase 4 나머지 제공자 연결: Google STT/OpenRouter의 계정·정책·예산과 Spark 유지 경계를 확인한 뒤 진행. Cloudflare 실제 단독 호출·저장만 검증했으며 다중 실제 제공자 합의는 아직 불가.
2. GCS·Cloud Tasks 등의 운영 인프라는 요금제 유지 조건과 충돌하므로 현재 연결하지 않음. 후속 승인 전 자동 전환하지 않음.

학생 녹음이나 비밀키를 개발 테스트나 GitHub에 넣지 않습니다. 유료 API·배포·기존 VM 변경은 수행하지 않았습니다.
