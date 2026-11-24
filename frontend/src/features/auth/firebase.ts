import { getApp, getApps, initializeApp } from "firebase/app";
import {
  browserLocalPersistence,
  connectAuthEmulator,
  getAuth,
  GoogleAuthProvider,
  onIdTokenChanged,
  setPersistence,
  signInWithPopup,
  signOut,
} from "firebase/auth";

export function createFirebaseSession(mode: "emulator" | "firebase") {
  const projectId = import.meta.env.VITE_FIREBASE_PROJECT_ID;
  const apiKey = import.meta.env.VITE_FIREBASE_API_KEY;
  const authDomain = import.meta.env.VITE_FIREBASE_AUTH_DOMAIN;
  if (!projectId || (mode === "firebase" && (!apiKey || !authDomain)))
    throw new Error("Firebase 웹 앱 설정을 확인하세요.");
  if (mode === "emulator" && !projectId.startsWith("demo-"))
    throw new Error("Emulator는 demo- 프로젝트만 사용합니다.");
  if (mode === "firebase" && import.meta.env.VITE_FIREBASE_AUTH_EMULATOR_URL)
    throw new Error("Firebase 모드에서 Emulator 설정을 제거하세요.");
  const app = getApps().length
    ? getApp()
    : initializeApp({
        projectId,
        apiKey: apiKey || "emulator-only",
        authDomain: authDomain || `${projectId}.firebaseapp.com`,
        appId: import.meta.env.VITE_FIREBASE_APP_ID,
      });
  const auth = getAuth(app);
  if (mode === "emulator" && !auth.emulatorConfig) {
    const url = new URL(
      import.meta.env.VITE_FIREBASE_AUTH_EMULATOR_URL ||
        "http://127.0.0.1:9099",
    );
    if (
      url.protocol !== "http:" ||
      !["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)
    )
      throw new Error("Emulator 주소는 로컬이어야 합니다.");
    connectAuthEmulator(auth, url.origin, { disableWarnings: true });
  }
  return {
    subscribe: (callback: (signedIn: boolean) => void) =>
      onIdTokenChanged(auth, (user) => callback(Boolean(user))),
    token: (refresh = false) =>
      auth.currentUser?.getIdToken(refresh) ?? Promise.resolve(null),
    async login() {
      await setPersistence(auth, browserLocalPersistence);
      await signInWithPopup(auth, new GoogleAuthProvider());
    },
    logout: () => signOut(auth),
  };
}
