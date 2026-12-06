# 정식 배포 실행·재검증 점검표

이 문서는 최초 실행과 재배포 순서다. 2026-12-06 실제 값은 `deploy/cloud-run/service.production.yaml`, `deploy/gcs-cors.production.json`과 `docs/production-deployment.md`에 기록했다. 템플릿의 자리표시는 새 환경을 만들 때만 검토 후 교체한다.

## 1. 한 리전에 배치

- Cloud Run, Cloud Tasks, 비공개 GCS 버킷을 가능한 한 같은 리전에 둔다.
- Cloud Tasks HTTP 대상은 최대 30분이므로 큐의 dispatch deadline을 1800초로 둔다.
- 버킷 공개 액세스 방지를 켜고 객체 버전관리/수명주기 기간을 기관 정책에 맞춘다.

## 2. 서비스 계정

- `sciencetalk-api`: Firebase 프로젝트의 Firestore 사용자 권한과 Authentication Viewer, 런타임 프로젝트의 지정 버킷 객체·지정 큐 작업 생성·Tasks 호출 계정 `actAs`.
- `sciencetalk-worker`: Firestore, 지정 버킷 객체, Speech-to-Text, 세 Secret 접근.
- `sciencetalk-tasks`: 작업자 Cloud Run 서비스의 invoker만 허용.
- JSON 서비스 계정 키는 만들지 않고 Cloud Run 연결 서비스 계정/ADC를 사용한다.

## 3. 저장소와 큐

1. 비공개 버킷을 만든다.
2. `deploy/gcs-cors.template.json`의 Vercel 도메인을 확정하고 버킷 CORS에 적용한다.
3. Cloud Tasks 큐를 만들고 재시도·동시 실행 한도를 작은 값으로 시작한다.
4. Cloudflare 계정 ID/토큰과 OpenRouter 키를 Secret Manager에 저장한다.

## 4. Cloud Run

1. `backend/Dockerfile` 이미지를 Artifact Registry에 빌드한다.
2. `deploy/cloud-run/service.template.yaml` 값을 확정한다.
3. 작업자 URL은 기본 `run.app` URL을 사용하고 `WORKER_URL`과 OIDC audience를 정확히 일치시킨다.
4. `/health`가 `0.41.0`, `firebase`, `multi`를 반환하는지 확인한다.
5. 실제 학생 자료가 아닌 합성/승인된 비학생 MP3로 업로드 검증 작업 하나를 실행한다.

## 5. Vercel

- Root Directory: `frontend`
- Build command: `npm run build`
- Output: `dist`
- `VITE_AUTH_MODE=firebase`
- `VITE_API_BASE_URL=https://API_CLOUD_RUN_URL`
- Firebase 웹 공개 설정만 `VITE_` 변수로 등록한다. 서버 API 키는 등록하지 않는다.

## 6. 합격 조건

- 사용자 A의 업로드/작업/전사본을 사용자 B가 조회할 수 없다.
- 브라우저 파일 본문은 Cloud Run API를 통과하지 않고 GCS로 전송된다.
- 중복 complete/Cloud Tasks 전달이 외부 ASR 호출을 중복 생성하지 않는다.
- 세 원본 응답이 불변 객체로 남고 편집본/이력과 분리된다.
- 발화 클릭 재생, 후보 선택, 직접 수정, 화자 일괄 변경, Enter 분할, 내보내기가 배포 주소에서 동작한다.
