# 비용 관리

현재 Firebase Auth·Firestore는 실제 `sciencetalk-studio`의 Spark이며, Cloudflare Workers Free에서 실제 전사 호출 1회를 검증했습니다. 음성은 서버 비공개 디스크에 저장합니다. Firebase Storage를 위해 Blaze로 전환하거나 결제 계정을 연결하지 않았습니다. `MONTHLY_BUDGET_KRW=500`은 개발 목표이며 하드 청구 상한이나 60분 처리 보장이 아닙니다. 아직 월 비용 예약/정산 엔진은 구현되지 않았습니다.

실제 Cloudflare는 UTC 일일 전송 예약 240회/7,200초 로컬 상한을 적용하며 한도 초과 시 다음 전송을 차단합니다. 다른 앱/PC 사용량과 제공자 잔여 무료량은 알지 못하며 로컬 한도를 청구 상한으로 보장하지 않습니다. 전송 미확정 예약은 반환하지 않습니다. 현재 Workers Free임을 대시보드에서 확인했고 프로그램은 요금제를 변경하지 않습니다. 실제 청구액 필드는 null로 둡니다. 상세: `cloudflare-live.md`.

Phase 4 모의 실행은 외부 ASR 호출 0회·제공자 비용 0원으로 고정하고 실제 실행 모드 입력을 받지 않습니다. Firestore 실행 이력 저장·조회는 Spark 사용량 한도에 포함됩니다. 이력은 최신 20개, 화면을 열었을 때만 조회하며 활성 실행은 3초 간격 최대 40회 확인합니다. 실제 유료 호출에는 아직 연결하지 않았으므로 모의 비용을 실제 견적으로 사용하지 않습니다.

Phase 3은 파일당 100MiB, 로컬 음성 저장 총 1GiB 기본 한도를 적용합니다. 작업 상태 조회는 검증 중에만 제한된 횟수로 수행하고, 작업자 오류에는 backoff를 적용합니다. Firebase의 무료 읽기·쓰기 한도는 계속 적용되며 무제한 사용을 보장하지 않습니다. [Storage 요금제 요구사항](https://firebase.google.com/docs/storage/faqs-storage-changes-announced-sept-2024?hl=en).

2026-11-24 공식 자료 확인값은 `config/provider-pricing.json`에 **참고용**으로 분리했습니다. 가격·환율·계정 조건 검증 전 유료 계산이나 승인 근거로 사용하지 않습니다.

- Cloudflare: [가격표](https://developers.cloudflare.com/workers-ai/platform/pricing/)의 일일 무료 10,000 Neurons와 turbo 46.63 Neurons/음성 분. 표의 $0.0005/분과 모델 페이지의 $0.000513/분 표시 차이를 발견해 미확정으로 기록했습니다. Free에서 한도 초과 오류, 유료 플랜 자동 전환 금지.
- Google: [STT 가격](https://cloud.google.com/speech-to-text/pricing)의 V2 표준 Dynamic Batch 목록 기본 단가는 $0.003/분. V1 무료 60분과 혼용하지 않습니다. 선택 모델·채널·소비 약정별 적용을 재확인해야 합니다.
- OpenRouter: [Qwen 모델](https://openrouter.ai/qwen/qwen3-asr-1.7b) 표시 가격은 과거 실행 참고값으로만 보존합니다. 신규 실행은 호출하지 않으므로 이번 경로의 예상 비용에 포함하지 않습니다.

Cloud Run·Tasks·GCS·Firestore·이미지 레지스트리·네트워크·로그 비용을 추가로 고려합니다. 현재 인프라 추정은 계산하지 않았습니다.

후속 구현: Firestore 트랜잭션으로 작업별 예상 비용 예약 → 제공자 사용량 기록 → 완료/실패 정산. 예산 부족·가격 미확정이면 유료 접수 차단. 타임아웃은 중복 과금 가능성을 먼저 확인하고 무조건 재시도하지 않습니다. Google 결제 알림만으로 모든 비용이 자동 차단된다고 설명하지 않습니다.
