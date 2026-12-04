# 도메인 없는 VM 개인 시험 실행

2026-12-04 사용자 선택: 공개 배포 대신 SSH 개인 접속을 먼저 확인합니다. 대상 VM의 공유 결과는 RAM 1.9GiB·여유 디스크 약 18GB이며 80/8000번은 기존 서비스가 사용합니다. Docker는 없습니다. 이 문서는 실제 VM 설치/실행 완료 보고가 아닙니다.

기존 웹서버·Chainlit·MySQL·방화벽·요금제·재부팅·시스템 Python을 변경하지 않습니다. 새 사용자 폴더에 독립 Python 3.12 환경과 화면 빌드만 준비합니다. API는 VM의 127.0.0.1:8010, 화면은 127.0.0.1:8011에 묶고 PC에서 SSH로 두 포트를 연결합니다. **외부 IP의 8010/8011 포트는 열지 않습니다.** 공개 운영에 사용하는 방법이 아니며 APP_ENV=production 기동 차단도 유지합니다. 다른 VM 사용자/관리자가 있는 경우 loopback/사용자 폴더만으로 그들에 대한 격리를 보장하지 않습니다.

## 준비할 묶음

개발 PC의 Firebase 공개 웹 설정을 사용해 별도 폴더로 빌드합니다. `VITE_AUTH_MODE=firebase`, `VITE_API_BASE_URL=http://localhost:8010`이어야 하며 기존 로컬 화면 빌드는 덮어쓰지 않습니다. `npm run build -- --outDir <별도 절대 경로>` 후 `python scripts/package-vm-preview.py --web <빌드 경로> --output <새 zip 경로>`를 실행합니다. 이미 존재하는 ZIP은 덮어쓰지 않습니다.

ZIP에는 backend 소스/잠금 의존성, 공개 화면 빌드, 실행기/안내/파일별 SHA-256만 넣습니다. `.env`, ADC/키, 녹음·ASR/검토 데이터, 가상환경/Node 의존성은 포함하지 않습니다. SHA는 전송 무결성 검사이며 서명은 아닙니다. 압축을 푼 폴더의 `web`에는 어떤 개인 파일도 추가하지 않습니다.

FileZilla가 이미 연결돼 있다면 왼쪽에서 ZIP을 선택해 오른쪽 `/home/user`에 업로드합니다. 기존 `chainlit_test`에는 풀지 않습니다. 새 빈 폴더에 푼 뒤 `python3 run-preview.py --host-info`로 도구·포트·VM 이름/zone만 읽어 확인할 수 있습니다. 토큰/키·전체 환경변수·VM 서비스 계정 토큰을 조회하지 않습니다.

## VM의 개인 폴더에서 준비

SSH 화면의 파일 업로드로 ZIP을 본인 홈에 올립니다. 새 빈 폴더에 압축을 풀고 그 안에서만 실행합니다. 기존 앱 폴더에 풀지 않습니다. 기본 Python이 3.12가 아니면 [uv의 사용자 설치](https://docs.astral.sh/uv/getting-started/installation/)와 [Python 3.12 관리](https://docs.astral.sh/uv/guides/install-python/)를 사용해 독립 환경을 만듭니다. 시스템 Python을 교체하지 않습니다. 아래 `uv` 명령은 uv가 설치된 경우이며, 설치가 필요하면 공식 설치 절차를 먼저 확인합니다.

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r backend/requirements.lock
uv pip install --python .venv/bin/python --no-deps -e backend
.venv/bin/python run-preview.py --init
```

ffmpeg/ffprobe가 필요합니다. 없다면 시스템 패키지 설치가 필요하므로 기존 서비스 영향을 확인한 다음 별도로 설치합니다. 실행기는 자동 설치·sudo·서비스 변경을 하지 않습니다. Node/npm/Docker는 VM에서 필요하지 않습니다.

`--init`은 본인 `~/.config/sciencetalk-preview/preview.env`(600)를 새로 만들며 기존 파일은 유지합니다. 저장 경로는 `~/.local/share/sciencetalk-preview`(700)입니다. 처음은 **실제 Firebase 인증/저장 + 합성 ASR**이고 실제 음성 외부 전송은 하지 않습니다. Cloudflare를 사용하려면 개인 서버 설정 파일에서 ASR_MODE=cloudflare와 기존 계정 ID/토큰을 직접 설정하고 앱의 명시적 전송 확인을 거칩니다. 키를 채팅/Git/명령행 인수로 보내지 않습니다. 학생 자료의 VM 복사·전송을 허용하는 절차가 아닙니다.

VM 프로젝트는 `virtualmachine-513909`, Firebase는 `sciencetalk-studio`로 다릅니다. Firebase 프로젝트에 결제 계정을 연결하지 않습니다. Firebase 사용자/Firestore에 접근할 인증이 VM에도 필요합니다. 이미 허가된 사용자 계정의 로컬 ADC 로그인 또는 별도 검토된 VM 서비스 계정을 사용합니다. 로그인 필요 시 `gcloud auth application-default login --no-launch-browser`의 안내를 따릅니다. 앱은 mock 인증으로 자동 전환하지 않으며, JSON 서비스 계정 키를 만들지 않습니다. [Google ADC 안내](https://docs.cloud.google.com/docs/authentication/application-default-credentials). IAM/VM 서비스 계정/기존 gcloud 설정은 실행기가 변경하지 않습니다.

```bash
.venv/bin/python run-preview.py --check
.venv/bin/python run-preview.py
```

`--check`는 파일/설정/도구/포트만 확인하며 Firebase 접속이나 ASR 호출을 하지 않습니다. 실제 Firebase 권한과 메모리 충분성을 증명하지 않습니다. 실행기는 한 API 프로세스와 정적 화면 프로세스만 시작하고 지정 데이터 폴더 잠금으로 중복 실행을 거부합니다. BLAS 연산 스레드를 1개로 제한합니다. 시작/상태 실패 또는 Ctrl+C 때 자신이 시작한 두 프로세스만 정리하고 저장 자료는 남깁니다. 다른 서비스 PID를 찾거나 종료하지 않습니다. 터미널을 닫으면 종료될 수 있으며 자동 재시작/상시 운영 서비스가 아닙니다.

## PC에서 접속

VM 터미널은 실행 상태로 둡니다. 아래 명령은 **VM 안이 아니라 본인 PC의 gcloud 터미널**에서 실행합니다. `ZONE`은 VM metadata의 instance/zone 마지막 부분으로 확인합니다. gcloud SSH 연결에 필요한 기존 로그인/권한이 있어야 하며, 이 명령은 SSH 키 등록이 필요할 수 있으므로 이미 사용 중인 접속 방법/조직 정책을 확인합니다.

```bash
gcloud compute ssh virtual-machine --project virtualmachine-513909 --zone ZONE -- -N -L 127.0.0.1:5174:127.0.0.1:8011 -L 127.0.0.1:8010:127.0.0.1:8010
```

SSH 터널 연결 뒤 PC 브라우저에서 `http://localhost:5174`를 엽니다. 기존 desktop 앱의 5173/8000과 겹치지 않습니다. 포트 5174/8010이 PC에서 사용 중이면 실행하지 말고 해당 프로그램을 확인합니다. Firebase 승인 도메인의 localhost와 로그인 계정을 확인합니다. 서버/화면 양쪽 포워딩이 모두 필요하며 SSH 창을 닫으면 접속이 끝납니다. [gcloud SSH 포트 전달](https://docs.cloud.google.com/sdk/gcloud/reference/compute/ssh).

로그인 → 기존/새 프로젝트 → 음성·작업 → 합성 체험 → 편집/저장 → 새로고침/내보내기를 확인합니다. PC의 원음 파일은 자동으로 VM에 복사되지 않으므로 기존 Firestore 작업의 원음 재생이 가능하다고 가정하지 않습니다. 합성 체험에서 먼저 확인합니다.

2GB VM의 기존 서비스와 함께 Kiwi/LDA·긴 녹음을 실제 검증하지 않았습니다. 여러 분석을 동시에 실행하지 않는 개인 시험부터 확인하며, 이 준비만으로 성능/상시 가용성/백업을 보장하지 않습니다. 공개 사용에는 별도 도메인/HTTPS·자원/권한·백업·운영 승인 및 검증이 필요합니다.
