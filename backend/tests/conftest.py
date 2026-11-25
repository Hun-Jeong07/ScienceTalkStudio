"""개인 Firebase 설정과 무관하게 모듈 초기화는 로컬 테스트 모드로 제한한다."""

import os

# app.main의 전역 앱이 개인 .env에 따라 실제 ADC를 사용하지 않게 한다.
# Emulator 테스트는 자체 Settings(auth_mode="emulator")를 명시한다.
os.environ["AUTH_MODE"] = "mock"
os.environ["APP_ENV"] = "test"
os.environ["ASR_MODE"] = "mock"
