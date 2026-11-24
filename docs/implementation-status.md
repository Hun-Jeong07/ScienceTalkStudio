# 개발 상태

업데이트: 2026-11-24. 기준: 첨부 마스터 프롬프트의 마지막 요청인 **Phase 0·1 우선 개발**. 전체 운영 서비스가 완성된 상태는 아닙니다.

## 구현 완료

- Windows 로컬 폴더·도구 조사, 프로젝트 전용 Python 3.12 가상환경, React/TS/Vite와 FastAPI 구조.
- `/health`, OpenAPI 문서, 프런트엔드 proxy 통신, pydantic-settings와 안전한 .env.example.
- 한국어 반응형 대시보드, 프로젝트 생성·목록·검색·상세, 연결 상태·이용 안내.
- 세 Mock 제공자의 공통 전사 형식, 합의/불일치/누락/부정/장애/타임아웃 시나리오.
- 샘플 전사 6구간 비교, 화자·텍스트·검토 상태 저장, 브라우저 초안, 원본·수정 이력 분리.
- revision 충돌 409, 소유권 검사, 입력 검증, 캐시 금지, 명시 CORS, CSV 수식 방지.
- TXT/CSV/JSON 내보내기, 단일 프로세스 개발 JSON 저장과 재시작 복원.
- 운영 Mock 기동 차단, 기본 거부 Firestore 규칙, Dockerfile 준비, GitHub Actions CI 설정.
- 요구사항 원본은 `docs/requirements-master.md`에 보존. AGENTS.md에 개발 핵심 원칙 반영.

## 실제 외부 연결 완료

- GitHub 비공개 저장소 생성. 서비스용 인증 비밀값이나 실제 연구 자료는 포함하지 않습니다.
- Firebase, Google Cloud, Cloudflare, OpenRouter, Vercel 서비스 연결은 **완료되지 않았습니다**. 음성 API 호출 0회. 클라우드 배포·자원 생성·VM 변경 없음.

## Mock으로만 동작

- 사용자 세션: 공개 개발 토큰. Google 로그인이나 승인된 실제 연구자 인증이 아님.
- 프로젝트 저장: `.local/mock-data.json`. Firestore가 아니며 단일 프로세스 전용.
- 전사: 합성 문자열 3세트, 합성 시간·화자. 음성 입력 분석이 아님.
- 합의 표시: 동일 합성 구간에서 문자열 일치 비교. ROVER·실제 시간 정렬·정확도 추정 아님.
- 수정 초안: 브라우저 localStorage. 서버에는 명시적으로 저장 버튼을 눌러 저장.

## 검증 완료

- 백엔드 **27개 테스트 통과**: 인증 실패, 프로젝트 격리/복원, 입력 검증, revision 충돌, 원본·이력, 내보내기, 비밀값 비노출, CORS, CSV 수식, Mock 시나리오, 원발화 공백/과학적 오류 보존.
- 프런트엔드 **4개 테스트 통과**: Mock·빈 화면, 프로젝트 생성, 초안·서버 저장, 연결 실패.
- TypeScript 검사 및 Vite production 빌드 성공. `pip check` 성공. npm 설치/보안 재검사 기준 **보고 취약점 0개**.
- 두 로컬 서버 기동 확인, `/health` 실제 HTTP 응답 및 브라우저 API 연결 확인.
- 실제 브라우저에서 프로젝트 생성 → 샘플 후보 비교 → 텍스트 수정 → 연구자 확인 → 새로고침 후 프로젝트/수정 확인 유지 검증.
- JSON 다운로드 파일을 직접 읽어 Mock 표기, 세 원본 후보, 6개 구간, 수정 이력과 수정 텍스트 포함 확인. TXT/CSV는 API 테스트로 검증.
- 390px 모바일 화면 조회 및 가로 넘침 없음 확인. 데스크톱 편집 화면 캡처 확인.
- GitHub Actions Linux CI **backend/frontend 모두 성공**: 코드 커밋 `7794abb`, [실행 결과](https://github.com/Hun-Jeong07/ScienceTalkStudio/actions/runs/45411705392). 로컬과 원격 main의 코드 커밋 일치 확인.

## 미구현과 알려진 한계

- Phase 2 운영 인증·승인·Firestore 및 Emulator 규칙 테스트.
- Phase 3 실제 파일 검증·비공개 GCS 업로드·작업 큐. 현재 업로드 UI는 제공하지 않음.
- Phase 4 세 실제 ASR 어댑터, 오디오 분할·시간 복원, 제공자별 실패·부분 성공 운영 처리.
- Phase 5 ROVER·정렬·합의 상태 전체·검토 우선순위와 검증 통계.
- Phase 6 음성 재생·파형·시간 수정·분할/병합·서버 자동 저장·다중 사용자 편집.
- VAD·교육과정 용어 DB·비용 예약과 정산·사용량 제한·보존/삭제 정책·클라우드 배포·성능 평가.
- `.local` JSON은 다중 프로세스 잠금을 제공하지 않으며 자동 삭제하지 않음. 합성 자료만 사용.
- Firestore 규칙은 준비용 기본 거부. 기존 프로젝트에 배포하지 않음.
- Python 테스트에 Starlette의 httpx 테스트 클라이언트 전환 관련 deprecation 경고 1개. 기능 실패는 아니며 후속 의존성 정리 대상.
- Docker 빌드, 실제 Firebase/GCP 권한, 실전 음성 품질은 검증하지 않았음. Linux CI는 위 실행에서 검증함.
- Vercel 팀 범위 403으로 기존 프로젝트 목록 미확인. Firebase/GCP는 사용 가능한 로컬 설정/CLI가 없어 계정 내부 상태 미확인.
- 공식 문서와 실제 API 반환을 구분. Cloudflare 가격 표시 차이 및 모델별 파일 제한/기능 조합은 실제 연결 전 재확인.

## 다음 작업

1. 기존 Firebase/GCP 프로젝트를 사용자가 선택하고 공개 프로젝트 설정만 로컬에 기록.
2. Phase 2 Firebase Google 로그인, pending 승인, 서버 ID Token 검증, Firestore 저장소와 소유권/협업 권한을 구현.
3. Emulator로 권한·역할 상승·프로젝트 격리를 검증한 다음 Phase 3 업로드·작업으로 진행.

운영 배포나 유료 ASR 실행 승인은 이번 작업에 포함되지 않습니다. 키 값을 채팅에 보내지 마세요.
