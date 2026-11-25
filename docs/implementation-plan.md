# 단계별 구현 계획

현재 Phase 2 실제 Firebase, Phase 3 업로드·작업 저장, Phase 4 모의 실행과 Cloudflare 단독 실제 전사·불변 결과 저장을 구현했습니다. Google/OpenRouter 어댑터는 오프라인 검증까지입니다. Spark 유지로 GCS·Cloud Tasks·운영 배포는 유보했습니다. 구체적 검증과 한계는 `implementation-status.md`, `cloudflare-live.md`를 참조합니다.

한 번에 전체 기능을 구현하지 않고 각 단계의 동작을 검증합니다.

1. **Phase 0 환경·문서**: 기존 폴더·도구·계정 접근 조사, 공식 제공자 문서와 미검증 조건 기록. 계정 권한 부족은 미확인으로 남깁니다.
2. **Phase 1 기반**: React/FastAPI, /health, 환경변수, 타입, CI, 로컬 개발 문서. 완료 기준은 두 서버 실행·통신 및 테스트/빌드 통과입니다.
3. **Phase 2 인증·프로젝트**: 실제 Firebase Google 로그인, pending 승인, 서버 Token 검증, Firestore 소유권과 협업 권한, Emulator 테스트 완료.
4. **Phase 3 업로드·작업**: Spark 유지 범위의 비공개 서버 디스크 업로드, FFprobe·해시 검증, jobId 즉시 발급, 로컬 검증 큐와 Firestore 상태 복원 구현. GCS·Cloud Tasks 전환은 후속 범위. IRB 확인 전 실제 학생 파일 비활성화.
5. **Phase 4 제공자**: Cloudflare, Google V2, OpenRouter 독립 어댑터와 원본 보존, 분할, 실패·부분 성공. 승인된 합성 음성으로만 유료 단독 호출 검증.
6. **Phase 5 검증**: 시간 정렬, 문자/어절 ROVER, 누락·불일치 상태, 분모가 명시된 비율 테스트. 다수결은 후보로만 제시.
7. **Phase 6 편집기**: 실제 Cloudflare 결과 연결·텍스트/화자/검토 상태 수동 저장·Firestore 이력·충돌 검사·TXT/CSV/JSON 내보내기 구현. 원본 오디오·파형·구간 재생·시간 수정·분할/병합·자동 저장·실시간 공동 편집은 후속입니다.
8. **Phase 7 고급 필터**: VAD 성능 실험, 제공된 교육과정 기반 용어 DB, 부정·수치 차이, 겹침·화자 불확실성. 추가 호출 예산 검사.
9. **Phase 8 배포**: 승인 후 기존 프로젝트 선택, Secret Manager, 최소 권한, Cloud Run min=0·max 제한·GPU 없음, Vercel 이용 조건 검토, 운영 전체 흐름 테스트.
10. **Phase 9 평가**: 허가된 정답 데이터로 CER/WER·누락·수정 시간 비교. 측정 전 개선 효과를 주장하지 않습니다.

다음 실행 단위는 Phase 4 실제 제공자 연결 조건 확인입니다. 요금제 유지와 양립하는 범위, 데이터 정책·키·지역·예산을 확인하고 유료 호출·클라우드 저장소·인프라 변경은 승인 후 진행합니다. 그전에는 모의 실행과 오프라인 계약 테스트를 유지합니다. 키 값을 채팅으로 요청하지 않습니다.
