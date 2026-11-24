# 분석 엔진 후속 구현 영역

Phase 5 이후 canonical schema → 시간 정렬 → 문자/어절 정렬 → ROVER → 검토 필터 순서로 개발합니다.

현재 샘플의 AGREED/DISAGREEMENT는 동일한 합성 구간 내 문자열 일치 여부만 비교합니다. ROVER, VAD, 정밀 시간 정렬, 실제 화자 인식, 품질 점수는 구현되지 않았습니다.

샘플 시간과 화자는 합성입니다. 학생의 과학적 오류를 자동으로 고치지 않으며 실제 원본 응답에서 없는 confidence나 timestamps를 만들어 넣지 않습니다.
