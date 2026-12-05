# 로컬 마감 버전 인수 검증

기능 추가 없이 0.40을 다시 실행하고 저장 결과를 확인하는 절차입니다. 현재 로컬 앱은 [사용 순서](usable-release.md), 데이터는 [저장 구조](data-model.md), HTTP는 [API 계약](api-contract.md)을 참조합니다. 소스와 동일한 커밋의 CI 결과를 근거로 사용하며 과거 다른 커밋의 녹색 표시를 대신하지 않습니다.

## 기존 도구와 로컬 확인

Python 3.12 가상환경·Node/npm·Java/FFmpeg는 준비된 환경을 재사용합니다. 개인 `.env`는 Git 제외이며 값이나 전체 설정을 출력하지 않습니다. 두 개발 서버 실행은 README의 `scripts/dev.ps1`을 사용합니다. 모드를 바꾸지 않았다면 실행 중인 서버를 단순 관측 시간 초과 때문에 중복 시작하지 않습니다. 재시작 전 진행 중인 업로드/전사와 큐를 확인합니다.

일반 서버 테스트는 `backend`에서 `../.venv/Scripts/python.exe -m pytest -q`, 화면은 `frontend`에서 `npm test`와 `npm run build`입니다. SDK 전용 테스트 1개는 일반 pytest에서 건너뛰고 루트 `npm run test:firebase`에서 Rules와 함께 실행합니다. Emulator는 루프백 `demo-sciencetalk`만 사용하며 실제 계정/학생 자료를 테스트 입력으로 사용하지 않습니다.

실제 로그인 브라우저에서는 프로젝트→기존 합성 체험→원본/파형·편집·저장본·통합 검증/평가 패널을 봅니다. 조회/미리보기만 검증하는 경우 자동 저장으로 실제 검토 상태를 바꾸지 않습니다. 실제 저장·분할/삭제 같은 쓰기 인수는 폐기 가능한 Mock/Emulator 자료에서 수행합니다. 실제 Cloudflare 확인을 반복 호출하는 스모크 테스트는 없습니다.

## CI 경계

- 서버 전체 테스트와 API 명세 재추출 대조.
- 화면 전체 테스트와 TypeScript/Vite 빌드.
- 실제 Auth/Firestore SDK Emulator와 브라우저 직접 접근 Rules.
- 같은 backend 작업에서 별도 Docker 빌드 문맥·이미지 사용자·운영 기동 차단·격리 HTTP 흐름·재시작 복원.

`scripts/container-smoke.py`는 생성한 36초 무음 WAV와 세 모의 결과만 사용해 업로드/준비→모의 전사→비교→발화 수정/이력→검증 보고서→선택 문맥→같은 버전 평가/근거 사본→ZIP 바이트 수/SHA 검증→다른 계정 차단을 수행합니다. 서버를 재시작한 뒤 같은 저장본·근거 사본·멱등 요청·ZIP을 다시 확인합니다. 이 절차 자체는 로컬 TestClient에서도 검증하지만 그 결과만으로 Docker 실행을 완료했다고 주장하지 않습니다.

## 컨테이너 확인

Docker가 있는 개발/CI 환경에서 루트 `python scripts/verify-container.py`를 실행합니다. 이 PC에서는 Docker 명령을 찾지 못했으므로 로컬 이미지 실행은 하지 않았고 CI의 실제 실행 결과를 확인합니다. Docker Desktop/가상화 도구를 자동 설치하거나 실제 클라우드에 이미지를 보내지 않습니다.

`backend/.dockerignore`는 Dockerfile·잠금 의존성·app만 허용하고 환경 파일/로컬 음성/테스트/가상환경/캐시를 제외합니다. [Docker 공식 빌드 문맥 설명](https://docs.docker.com/build/concepts/context/)에 따라 적용하며, COPY 목록만으로 빌드 문맥 전송이 제한된다고 가정하지 않습니다. context-check 단계의 파일 목록과 합성 환경 표식을 실제로 대조합니다. 표식은 기존 파일을 덮어쓰지 않으며 생성한 내용이 그대로일 때만 정리합니다.

runtime 이미지는 현재 Dockerfile로 빌드합니다. 비 root 사용자를 확인하고 기본 `APP_ENV=production` 기동이 Firebase·GCS·Cloud Tasks·작업자·제공자 필수 설정이 없으면 실패하는지 검사합니다. 합성 인수 컨테이너에만 `APP_ENV=test`, `AUTH_MODE=mock`, `ASR_MODE=mock`을 지정합니다. 운영 기동은 모든 내구 저장·작업자 설정을 명시한 경우에만 허용합니다.

테스트 컨테이너는 외부 네트워크 없음·공개 포트 없음·호스트 폴더 마운트 없음·CPU 1개/메모리 512MiB 제한입니다. 이 값은 인수 실행 상한이며 실제 운영 자원 권고/성능 측정이 아닙니다. 컨테이너 내부 loopback HTTP로 API를 검사하고 같은 컨테이너를 재시작해 쓰기 계층의 Mock 자료 복원을 확인합니다. 컨테이너 삭제 뒤 자료가 남는 운영 영속 저장을 검증한 것은 아닙니다.

이 실행에서 생성한 UUID 이름의 컨테이너/이미지만 정리합니다. 레지스트리 push·Vercel/Cloud Run 배포·기존 VM·IAM·요금/결제 설정은 변경하지 않습니다. 실제 인증 SDK·Firestore의 인수는 별도 Emulator 작업이며, 네트워크를 끈 Mock 컨테이너가 실제 Firebase/Cloudflare 연동의 증거를 대신하지 않습니다.

## 남은 인수 조건

별도 공개 임시 자료 보존 프로토콜도 컨테이너 내부에서 실행합니다(`retention-fixture.md`). ASR 합성 파일 제거 후 독립 검토본 내보내기와 기존 앱 합성 전사본 불변을 대조합니다. 이는 실제 앱/Firestore 자료의 삭제 실행 인수가 아닙니다.

배포 승인·선택한 인프라·E1 제공자/가격·E2 원문·E3 학생 연구·E5 통제 실험은 실제 승인된 자료와 환경에서 검증해야 합니다. F1 물리 보존 실행, F3 금액 예산, F4 내구 클라우드 워커가 없는 상태에서 이들의 실패 복구를 통과했다고 주장하지 않습니다. 동적 반환의 모든 필드 정적 스키마·실제 배포/여러 인스턴스·전체 긴 녹음 수용성까지 F8 전체가 끝난 것은 아닙니다.
