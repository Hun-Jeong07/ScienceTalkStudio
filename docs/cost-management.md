# 비용 관리

현재는 로컬 Mock으로만 동작하며 실제 전사 API를 호출하지 않습니다. `MONTHLY_BUDGET_KRW=500`은 개발 목표이며 하드 청구 상한이나 60분 녹음 처리 보장이 아닙니다. 아직 비용 예약/정산 엔진은 구현되지 않았습니다.

2026-11-24 공식 자료 확인값은 `config/provider-pricing.json`에 **참고용**으로 분리했습니다. 가격·환율·계정 조건 검증 전 유료 계산이나 승인 근거로 사용하지 않습니다.

- Cloudflare: [가격표](https://developers.cloudflare.com/workers-ai/platform/pricing/)의 일일 무료 10,000 Neurons와 turbo 46.63 Neurons/음성 분. 표의 $0.0005/분과 모델 페이지의 $0.000513/분 표시 차이를 발견해 미확정으로 기록했습니다. Free에서 한도 초과 오류, 유료 플랜 자동 전환 금지.
- Google: [STT 가격](https://cloud.google.com/speech-to-text/pricing)의 V2 표준 Dynamic Batch 목록 기본 단가는 $0.003/분. V1 무료 60분과 혼용하지 않습니다. 선택 모델·채널·소비 약정별 적용을 재확인해야 합니다.
- OpenRouter: [Qwen 모델](https://openrouter.ai/qwen/qwen3-asr-1.7b) 표시 가격 $0.000008/초. 실제 라우팅 제공자·사용량 응답·실패 과금 검증은 대기 중입니다.

Cloud Run·Tasks·GCS·Firestore·이미지 레지스트리·네트워크·로그 비용을 추가로 고려합니다. 현재 인프라 추정은 계산하지 않았습니다.

후속 구현: Firestore 트랜잭션으로 작업별 예상 비용 예약 → 제공자 사용량 기록 → 완료/실패 정산. 예산 부족·가격 미확정이면 유료 접수 차단. 타임아웃은 중복 과금 가능성을 먼저 확인하고 무조건 재시도하지 않습니다. Google 결제 알림만으로 모든 비용이 자동 차단된다고 설명하지 않습니다.
