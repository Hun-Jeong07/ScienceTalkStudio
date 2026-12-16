# ScienceTalk Studio V1.0 — 기말 발표·제출 정리

## 제출 링크

- 소스코드: [GitHub 저장소](https://github.com/Hun-Jeong07/ScienceTalkStudio)
- 제출 기준 커밋: [`f254694`](https://github.com/Hun-Jeong07/ScienceTalkStudio/commit/f254694efc7be57a3c1170260702ace0cf1f4b59)
- 서비스 화면: [ScienceTalk Studio](https://sciencetalk-studio.vercel.app/)
- 공개 합성 체험: [합성 자료 데모](https://sciencetalk-studio.web.app/)
- 설명문 원본: [ScienceTalk Studio 설명 문서](https://docs.google.com/document/d/19emFS7pMtk60qMJ57iSWjI-YytuuDNIHJkk4QkWhVsU/edit?usp=sharing)

실제 학생 음성은 동의와 기관 승인이 없는 상태에서 외부 ASR로 전송하지 않는다. 공개 데모는 말소리가 아닌 합성 자료를 사용한다.

## 1. 누구의 어떤 교육적 문제를 해결했는가

과학 수업의 소집단 담화는 여러 학생이 빠르게 대화하기 때문에, 연구자나 교사가 녹음을 들으며 발화자·시간·전사문을 직접 정리하는 데 많은 시간이 든다. 일반 음성 인식 결과만 사용하면 다음 문제가 생긴다.

- 긴 구간이 한 발화로 묶인다.
- 모델마다 단어와 숫자·단위·부정 표현이 다르다.
- 발화자 이름과 실제 발화의 연결이 불확실하다.
- 연구자가 수정한 내용과 원래 ASR 결과가 섞이면 연구 자료의 출처를 추적하기 어렵다.

ScienceTalk Studio는 연구자가 발화별 음성을 듣고, Cloudflare Whisper와 Google STT 결과를 비교하며, 필요할 때 CLOVA Note XLSX를 추가해 직접 검토할 수 있도록 만든 도구다.

## 2. 왜 이 방법을 선택했는가

한 모델의 결과를 정답으로 가정하지 않고, 서로 독립적인 결과를 나란히 보여 주는 방식을 선택했다. 두 자동 ASR의 일치·부분 일치·불일치를 표시하고, CLOVA 결과는 사람이 수정했을 가능성이 있는 외부 자료이므로 자동 ASR과 동일한 투표로 취급하지 않는다.

구성은 다음과 같다.

1. 사용자가 MP3/WAV를 업로드한다.
2. Cloudflare Whisper와 Google STT V2가 독립적으로 전사한다.
3. 연구자가 같은 녹음의 CLOVA Note XLSX를 선택적으로 가져온다.
4. 시간축과 텍스트 유사도로 결과를 정렬하고, 불확실한 연결은 표시만 한다.
5. 연구자는 발화별 음성을 듣고 전사문·화자·시간·검토 상태를 수정한다.
6. 수정본과 원본 ASR/XLSX를 분리 저장하고 TXT·CSV·JSON으로 내보낸다.

## 개발 구조

ScienceTalk Studio는 화면과 음성 처리 서버를 분리한 구조다.

| 영역 | 기술과 역할 |
| --- | --- |
| 프런트엔드 | React + TypeScript + Vite. 업로드, 로그인, 결과 비교, 전사 편집, 파형 재생, 품질 검사, 내보내기 화면을 담당한다. |
| 음성 재생 | 인증 헤더를 전달하는 Service Worker와 HTTP Range API를 사용한다. 원본 MP3 전체를 한 번에 내려받지 않고 최대 4MiB 구간으로 재생한다. |
| 백엔드 | Python FastAPI. 작업 생성, 업로드 검증, ASR 실행 관리, 결과 정렬, CLOVA 가져오기, 편집 저장, 수정 이력, 품질 검사를 담당한다. |
| 인증·권한 | Firebase Google 로그인과 ID Token 검증. 프로젝트 소유권·공유 권한을 서버에서 다시 확인한다. |
| 데이터베이스 | Firestore에 프로젝트, 작업 상태, 연구자 수정본, revision, 감사 이력을 저장한다. |
| 파일 저장 | 비공개 Cloud Storage에 원본 음성, 제공자별 원본 응답, CLOVA XLSX를 저장한다. 원본은 수정하지 않는다. |
| 비동기 작업 | 긴 전사 작업은 작업 상태와 큐 경계를 사용해 웹 요청과 분리한다. |
| 전사 제공자 | Cloudflare Whisper와 Google STT V2가 신규 자동 전사를 담당한다. CLOVA Note는 사용자가 XLSX를 추가할 때만 사용한다. OpenRouter는 신규 실행에서 호출하지 않는다. |
| 배포 | 프런트엔드는 Vercel, Python API는 Google Cloud Run을 기준으로 구성한다. 로컬에서는 프런트엔드와 백엔드를 각각 실행할 수 있다. |

### 데이터 흐름

`브라우저 로그인 → Firebase Token 발급 → FastAPI 인증·권한 확인 → 음성 업로드 검증 → 비공개 저장소 보관 → Cloudflare·Google 독립 전사 → Firestore에 작업 상태 저장 → 발화 시간축·텍스트 비교 → 연구자 편집·자동 저장 → 수정 이력 보존 → TXT/CSV/JSON 내보내기`

프런트엔드는 전사 원문을 임의로 정답 처리하지 않는다. 백엔드는 제공자별 원문과 연구자 수정본을 분리하고, 모든 변경 요청에 revision과 원본 결과 해시를 확인한다. 그래서 다른 사용자의 프로젝트를 조회하거나 수정본이 원본 ASR 결과를 덮어쓰는 것을 막을 수 있다.

### 개발·운영 환경 구분

- 개발 환경: Windows PowerShell, 로컬 FastAPI, Vite 개발 서버, Mock 또는 Firebase Emulator
- 합성 체험: 외부 ASR을 호출하지 않는 공개 데모
- 운영 구조: Vercel 프런트엔드, Cloud Run API, Firebase Auth/Firestore, 비공개 Cloud Storage
- 보안 원칙: API 키와 토큰은 환경 변수·Secret Manager에만 두고 GitHub와 발표 자료에는 포함하지 않는다.

Firebase Auth/Firestore는 로그인·권한·수정 이력을 담당하고, 원본 음성과 제공자 원본 응답은 비공개 저장소에 보존한다. 대용량 음성은 전체 Blob으로 내려받지 않고 인증된 HTTP Range 요청으로 작은 구간만 재생한다.

## 3. 실제로 시험한 결과

합성 과학 수업 담화와 모의 ASR 결과로 다음 흐름을 검증했다.

`음성 업로드 → 2개 ASR 모의 실행 → CLOVA XLSX 가져오기 → 결과 정렬·비교 → 발화·화자 수정 → 저장 → 새로고침 후 복구 → 품질 검사 → TXT/CSV/JSON 내보내기`

검증 결과:

- 백엔드 전체 테스트: 682개 통과, 2개 스킵
- 프런트엔드 전체 테스트: 418개 통과
- Firebase Emulator 테스트: 통과
- API 계약: 112개 경로 검증
- TypeScript/Vite 프로덕션 빌드: 성공
- GitHub Actions CI #81: 성공
- HTTP Range 재생의 206/400/416 계약과 원본 해시 검증: 통과
- 수동 CLOVA 매칭, 동시 수정 revision 충돌, 자동 저장 실패 후 재시도: 모의 검증

공개 체험에서는 합성 자료만 사용한다. 실제 학생 녹음에 대한 새 ASR 호출이나 연구 결과의 정확도 주장은 하지 않았다.

## 발표에서 쉽게 설명할 수 있는 예시

예를 들어 학생이 “부피가 커지니까 압력이 낮아져”라고 말했다고 하자. Whisper가 “부피가 커지니까”, Google STT가 “부피가 커지면”, CLOVA가 “부피가 커지니까”라고 기록할 수 있다. 앱은 이 차이를 숨기지 않고 발화별로 보여 준다. 연구자는 해당 구간의 원본 음성을 듣고 실제 표현을 선택하거나 직접 수정한다.

즉, 이 시스템의 핵심은 AI가 전사문을 자동 확정하는 것이 아니라, 여러 결과의 차이를 찾아 연구자가 더 빠르고 정확하게 최종 전사본을 만드는 것이다.

## 실제 운영 비용 예시

60분 녹음 한 개를 Cloudflare와 Google 두 곳에 각각 한 번 전송한다고 가정하면, Google STT V2는 약 **$0.96**, Cloudflare Whisper는 약 **$0.03** 수준이다. Cloudflare의 일일 무료 할당을 사용할 경우 실제 청구액은 더 낮을 수 있다. 따라서 ASR 비용만 보면 60분 한 개에 약 **$0.96~$0.99**, 1달러=1,400원으로 계산하면 약 **1,350~1,400원**이다.

Firebase·Firestore, Cloud Run, Vercel은 각 서비스의 무료 사용량 안에서는 추가 비용이 없을 수 있다. 다만 저장된 음성의 크기, 반복 재생으로 발생하는 네트워크 전송, 재전사·재시도 횟수에 따라 실제 비용은 달라진다. CLOVA XLSX는 앱에서 파일을 가져오는 방식이므로 별도 CLOVA API 호출 비용은 발생하지 않는다.

## 4. 실패 사례와 사용하면 안 되는 상황

다음 상황에서는 결과를 자동 정답으로 사용하면 안 된다.

- 학생 음성을 외부 서비스로 보낼 동의·기관 승인이 없는 경우
- 녹음과 CLOVA XLSX가 같은 파일인지 확인되지 않은 경우
- 모델 결과가 하나뿐이거나 시간축 정렬이 불확실한 경우
- 화자 후보만 있고 음향 기반 화자 분리가 확인되지 않은 경우
- 숫자·단위·부정 표현이 모델마다 다른 경우
- 시작·종료 시각이 없거나 0초인 구간
- 연구자 확인 없이 합의 후보를 최종 전사로 내보내려는 경우

OpenRouter Qwen은 신규 실행에서 비활성화했다. 과거 실행 기록은 읽을 수 있지만, 현재 신규 자동 전사는 Cloudflare와 Google 두 모델을 사용한다. 시스템은 학생의 말더듬·반복·비문·과학적 오류를 자동으로 교정하거나 삭제하지 않는다.

## 5. 다른 사람이 다시 실행하거나 수정할 수 있는가

가능하다. 소스는 GitHub에 공개되어 있고, 최신 제출 커밋은 `9b76dc4`다. Windows PowerShell 기준 기본 실행은 다음과 같다.

```powershell
git clone https://github.com/Hun-Jeong07/ScienceTalkStudio.git
cd ScienceTalkStudio
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.lock
.\.venv\Scripts\python.exe -m pip install -e backend --no-deps
npm.cmd --prefix frontend ci
```

개발 서버:

```powershell
.\scripts\dev.ps1 backend
.\scripts\dev.ps1 frontend
```

브라우저에서 `http://localhost:5173`을 열고, 외부 ASR 없이 합성 체험을 실행할 수 있다. 전체 검증은 다음 명령으로 수행한다.

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -q
cd ..\frontend
npm.cmd test
npm.cmd run build
```

실제 Firebase·Cloudflare·Google 연결은 각자의 승인된 환경 변수와 인증이 필요하다. API 키·토큰은 GitHub나 발표 자료에 넣지 않는다.

## 가장 어려웠던 기술적 난관과 배운 점

가장 어려웠던 부분은 60MB 이상 원본 음성을 Cloud Run 응답 한도에 걸리지 않게 재생하면서도 Firebase 인증과 프로젝트 권한 검사를 모든 요청에 유지하는 일이었다. 이를 해결하기 위해 Service Worker가 인증 헤더를 전달하고, 백엔드는 최대 4MiB Range 응답만 반환하도록 구성했다. 그 결과 브라우저가 전체 음성을 한 번에 메모리에 올리지 않고 발화 구간을 재생할 수 있게 됐다.

두 번째 난관은 서로 다른 모델의 발화 경계가 맞지 않는 문제였다. 이를 해결하면서 시간축, 원본 해시, 제공자별 원문, 연구자 수정본을 분리해야 한다는 점을 배웠다. 합의율이 높아도 자동으로 정답을 확정하지 않고, 근거와 불확실성을 함께 보여 주는 것이 연구 도구에 더 안전하다는 것도 배웠다.

세 번째로 자동 저장을 추가하면서 동시 수정 충돌을 고려했다. 저장 요청에는 revision을 포함하고, 충돌 시 초안을 버리지 않고 연구자가 다시 확인하도록 했다. 이 과정에서 기능 구현보다 데이터 출처와 변경 이력 보존이 더 중요하다는 것을 배웠다.

## 발표 시연 순서(간단한 대본)

1. 공개 합성 데모에 접속해 프로젝트와 체험 실행을 연다.
2. 결과 비교 화면에서 Cloudflare·Google 결과와 CLOVA 결과를 나란히 보여 준다.
3. 발화 카드를 눌러 해당 구간을 재생하고, 전사문과 화자 이름을 수정한다.
4. 우선순위 필터와 최종 품질 검사를 실행한다.
5. 저장 후 화면을 새로고침해 수정본과 선택 위치가 복구되는 것을 보여 준다.
6. TXT·CSV·JSON 다운로드를 보여 주고, 원본 결과와 연구자 수정본이 분리 보존된다고 설명한다.
7. 마지막으로 실제 학생 음성은 승인 없이는 외부 전사하지 않는다고 밝힌다.

## 한계와 다음 단계

현재 결과는 연구자 검토를 돕는 도구이지 완전 자동 전사 판정기가 아니다. 실제 연구 자료를 사용한 정확도·검토 시간 개선 효과는 아직 별도 승인과 평가용 정답 전사본이 필요하다. 향후에는 승인된 합성·비학생 자료로 장시간 운영 성능을 추가 측정하고, 실제 운영 배포 인증이 가능한 환경에서 Cloud Run/Vercel 배포 상태를 재확인할 수 있다.
