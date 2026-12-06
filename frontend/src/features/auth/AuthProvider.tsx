import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import type { AppUser, AuthMode } from "../../types";
import { api } from "../../services/api";
import { setTokenProvider } from "../../services/auth-token";
import type { createFirebaseSession } from "./firebase";

export const authMode = (import.meta.env.VITE_AUTH_MODE || "mock") as AuthMode;
interface Session {
  user: AppUser | null;
  loading: boolean;
  error: string;
  recovery: "" | "login" | "retry";
  mode: AuthMode;
  refresh: () => Promise<void>;
  login: () => Promise<void>;
  logout: () => Promise<void>;
  switchMock: (token: string) => void;
}
const Context = createContext<Session | null>(null);
function loginMessage(error: unknown) {
  const code =
    error && typeof error === "object" && "code" in error
      ? String(error.code)
      : "";
  const messages: Record<string, string> = {
    "auth/popup-closed-by-user": "로그인이 취소되었습니다.",
    "auth/popup-blocked": "팝업을 허용한 뒤 다시 시도하세요.",
    "auth/cancelled-popup-request": "열린 로그인 창을 확인하세요.",
    "auth/network-request-failed": "네트워크 연결을 확인하세요.",
    "auth/unauthorized-domain": "로그인이 허용되지 않은 접속 주소입니다.",
    "auth/operation-not-allowed": "Google 로그인이 활성화되지 않았습니다.",
    "auth/invalid-api-key": "로그인 설정을 확인하세요.",
    "auth/user-disabled": "사용할 수 없는 계정입니다.",
  };
  return (
    messages[code] ||
    (code.startsWith("auth/")
      ? "로그인할 수 없습니다. 다시 시도하세요."
      : error instanceof Error
        ? error.message
        : "로그인할 수 없습니다.")
  );
}
export function classifyAuthFailure(error: unknown): {
  message: string;
  recovery: "login" | "retry";
} {
  const status =
    error &&
    typeof error === "object" &&
    "status" in error &&
    typeof error.status === "number"
      ? error.status
      : null;
  if (status === 401)
    return {
      message: "로그인 시간이 만료되었습니다.",
      recovery: "login",
    };
  if (
    (status !== null && status >= 500) ||
    error instanceof TypeError
  )
    return {
      message: "로그인 서버에 잠시 연결할 수 없습니다.",
      recovery: "retry",
    };
  return { message: loginMessage(error), recovery: "login" };
}
export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AppUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [recovery, setRecovery] = useState<"" | "login" | "retry">("");
  const sdk = useRef<ReturnType<typeof createFirebaseSession> | null>(null);
  const generation = useRef(0);
  async function refresh() {
    const current = ++generation.current;
    setLoading(true);
    setError("");
    setRecovery("");
    try {
      const health = await api.health();
      if (health.auth_mode !== authMode)
        throw new Error("화면과 서버의 인증 모드가 다릅니다.");
      const profile = await api.me();
      if (current === generation.current) setUser(profile);
    } catch (e) {
      if (current === generation.current) {
        const failure = classifyAuthFailure(e);
        setUser(null);
        setError(failure.message);
        setRecovery(failure.recovery);
      }
    } finally {
      if (current === generation.current) setLoading(false);
    }
  }
  function switchMock(token: string) {
    setUser(null);
    sessionStorage.setItem("sciencetalk.mock-user", token);
    setTokenProvider(async () => token);
    void refresh();
  }
  useEffect(() => {
    let active = true;
    let unsubscribe = () => {};
    async function initialize() {
      if (authMode === "mock") {
        const token =
          sessionStorage.getItem("sciencetalk.mock-user") || "mock-researcher";
        setTokenProvider(async () => token);
        await refresh();
        return;
      }
      if (!["firebase", "emulator"].includes(authMode)) {
        setError("인증 모드를 확인하세요.");
        setLoading(false);
        return;
      }
      try {
        const { createFirebaseSession } = await import("./firebase");
        if (!active) return;
        sdk.current = createFirebaseSession(
          authMode as "firebase" | "emulator",
        );
        setTokenProvider((refresh) => sdk.current!.token(refresh));
        unsubscribe = sdk.current.subscribe((signedIn) => {
          if (!active) return;
          if (signedIn) {
            setError("");
            setRecovery("");
            setTokenProvider((refresh) => sdk.current!.token(refresh));
            void refresh();
          } else {
            generation.current++;
            setUser(null);
            setLoading(false);
          }
        });
      } catch (e) {
        if (active) {
          const failure = classifyAuthFailure(e);
          setError(failure.message);
          setRecovery(failure.recovery);
          setLoading(false);
        }
      }
    }
    void initialize();
    const expired = () => {
      generation.current++;
      setUser(null);
      setLoading(false);
      setError("로그인 시간이 만료되었습니다.");
      setRecovery("login");
      if (sdk.current) void sdk.current.logout();
    };
    window.addEventListener("sciencetalk:unauthorized", expired);
    return () => {
      active = false;
      generation.current++;
      unsubscribe();
      window.removeEventListener("sciencetalk:unauthorized", expired);
    };
  }, []);
  async function login() {
    setError("");
    setRecovery("");
    try {
      if (authMode === "mock") switchMock("mock-researcher");
      else if (sdk.current) await sdk.current.login();
      else throw new Error("Firebase 설정을 확인하세요.");
    } catch (e) {
      const failure = classifyAuthFailure(e);
      setError(failure.message);
      setRecovery(failure.recovery);
    }
  }
  async function logout() {
    generation.current++;
    setUser(null);
    setError("");
    setRecovery("");
    setTokenProvider(async () => null);
    sessionStorage.removeItem("sciencetalk.mock-user");
    if (sdk.current) await sdk.current.logout();
  }
  return (
    <Context.Provider
      value={{
        user,
        loading,
        error,
        recovery,
        mode: authMode,
        refresh,
        login,
        logout,
        switchMock,
      }}
    >
      {children}
    </Context.Provider>
  );
}
export function useAuth() {
  const session = useContext(Context);
  if (!session) throw new Error("AuthProvider가 필요합니다.");
  return session;
}
