"""서버 운영자 전용 명령. HTTP에서 관리자 권한을 생성하는 경로는 제공하지 않는다."""
import argparse

from firebase_admin import firestore

from app.config import Settings
from app.services.firebase import firebase_app, firestore_client


def main():
    parser = argparse.ArgumentParser(description="ScienceTalk 관리자 초기 지정")
    parser.add_argument("command", choices=["bootstrap-admin"])
    parser.add_argument("--uid", required=True)
    arguments = parser.parse_args()
    if "/" in arguments.uid or not 1 <= len(arguments.uid) <= 128:
        parser.error("올바른 Firebase UID를 입력하세요.")
    settings = Settings()
    if settings.auth_mode == "mock":
        parser.error("Firebase 또는 Emulator 모드에서만 실행합니다.")
    db = firestore_client(firebase_app(settings))
    ref = db.collection("users").document(arguments.uid)

    @firestore.transactional
    def promote(transaction):
        if not ref.get(transaction=transaction).exists:
            raise RuntimeError("먼저 앱에서 해당 계정으로 로그인하세요.")
        transaction.update(ref, {"role": "admin", "approved": True})

    promote(db.transaction())
    print("관리자 지정 완료. 앱에서 승인 상태를 새로고침하세요.")


if __name__ == "__main__":
    main()
