import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../services/api";
import { setTokenProvider } from "../services/auth-token";
import { segmentRange, validateAudioInfo } from "../services/original-audio";

const hash = "a".repeat(64);
const info = { format: "wav", size_bytes: 4, duration_seconds: 10 };
let originalServiceWorker: PropertyDescriptor | undefined;

afterEach(() => {
  vi.unstubAllGlobals();
  setTokenProvider(async () => null);
  if (originalServiceWorker)
    Object.defineProperty(navigator, "serviceWorker", originalServiceWorker);
  else Reflect.deleteProperty(navigator, "serviceWorker");
  originalServiceWorker = undefined;
});

describe("인증된 Range 원본 음성", () => {
  it("same-origin 오디오 경로를 만들고 토큰은 worker 메시지로만 제공한다", async () => {
    const listeners = new Map<string, EventListener>();
    const controller = {
      scriptURL: new URL("/audio-range-sw.js", window.location.href).href,
    };
    const serviceWorker = {
      controller,
      register: vi.fn().mockResolvedValue({}),
      ready: Promise.resolve({}),
      addEventListener: vi.fn((type: string, listener: EventListener) =>
        listeners.set(type, listener),
      ),
      removeEventListener: vi.fn(),
    };
    originalServiceWorker = Object.getOwnPropertyDescriptor(
      navigator,
      "serviceWorker",
    );
    Object.defineProperty(navigator, "serviceWorker", {
      configurable: true,
      value: serviceWorker,
    });
    setTokenProvider(async (refresh) =>
      refresh ? "refreshed-private-token" : "private-token",
    );

    const signal = new AbortController().signal;
    const url = await api.originalAudio(
      { project_id: "p/one", job_id: "j one", run_id: "r1" },
      signal,
    );
    expect(serviceWorker.register).toHaveBeenCalledWith(
      "/audio-range-sw.js",
      { scope: "/", updateViaCache: "none" },
    );
    expect(url).toBe("/__private_audio/p%2Fone/j%20one");
    expect(url).not.toContain("token");
    await api.originalAudio(
      { project_id: "p/one", job_id: "j one", run_id: "r2" },
    );
    expect(serviceWorker.register).toHaveBeenCalledTimes(1);

    const port = { postMessage: vi.fn(), close: vi.fn() };
    const event = {
      origin: window.location.origin,
      source: controller,
      data: { type: "audio-auth-request", refresh: true },
      ports: [port],
    } as unknown as MessageEvent;
    listeners.get("message")!(event);
    await vi.waitFor(() =>
      expect(port.postMessage).toHaveBeenCalledWith({
        token: "refreshed-private-token",
        apiBase: "",
      }),
    );
    expect(port.close).toHaveBeenCalled();
  });

  it("Range 플레이백은 전체 파일 Blob이나 브라우저 SHA-256 다운로드를 만들지 않는다", () => {
    expect(() =>
      validateAudioInfo(
        { ...info, size_bytes: 100 * 1024 * 1024 + 1 },
        hash,
      ),
    ).not.toThrow();
    expect(() => validateAudioInfo({ ...info, size_bytes: 0 }, hash)).toThrow();
    expect(() => validateAudioInfo(info, "invalid")).toThrow();
  });

  it.each([
    [null, 1000],
    [0, null],
    [-1, 1000],
    [2000, 1000],
    [1000, 1000],
    [NaN, 1000],
    [10000, 11000],
  ])("잘못된 구간 %s..%s를 처음부터 재생하지 않는다", (start_ms, end_ms) => {
    expect(segmentRange({ start_ms, end_ms }, 10)).toBeNull();
  });

  it("유효한 구간을 원본 시간으로 변환하고 끝을 음성 길이 안으로 제한한다", () => {
    expect(segmentRange({ start_ms: 6000, end_ms: 12000 }, 10)).toEqual({
      start: 6,
      end: 10,
    });
  });
});
