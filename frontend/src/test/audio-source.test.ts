import { afterEach, describe, expect, it, vi } from "vitest";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import { api } from "../services/api";
import { setTokenProvider } from "../services/auth-token";
import {
  readOriginalAudio,
  segmentRange,
  validateAudioInfo,
} from "../services/original-audio";

const bytes = new Uint8Array([82, 73, 70, 70]);
const hash = bytesToHex(sha256(bytes));
const info = { format: "wav", size_bytes: bytes.length, duration_seconds: 10 };
afterEach(() => {
  vi.unstubAllGlobals();
  setTokenProvider(async () => null);
});
describe("인증된 원본 음성", () => {
  it("토큰은 헤더로만 보내고 갱신 후에도 중단 신호를 유지한다", async () => {
    setTokenProvider(async (refresh) =>
      refresh ? "renewed-test" : "initial-test",
    );
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(
        new Response(bytes, { headers: { "Content-Type": "audio/wav" } }),
      );
    vi.stubGlobal("fetch", fetcher);
    const signal = new AbortController().signal;
    const result = await api.originalAudio(
      { project_id: "p1", job_id: "j1", run_id: "r1" },
      signal,
    );
    expect(result.status).toBe(200);
    expect(fetcher).toHaveBeenCalledTimes(2);
    for (const [url, init] of fetcher.mock.calls) {
      expect(url).toBe("/api/v1/projects/p1/jobs/j1/audio");
      expect(init.signal).toBe(signal);
      expect(url).not.toContain("test");
    }
    expect(fetcher.mock.calls[1][1].headers.Authorization).toBe(
      "Bearer renewed-test",
    );
  });
  it("응답의 크기·형식·원본 SHA-256을 확인한다", async () => {
    const audio = await readOriginalAudio(
      new Response(bytes, { headers: { "Content-Type": "audio/wav" } }),
      info,
      hash,
      new AbortController().signal,
    );
    expect(audio.size).toBe(4);
    expect(audio.type).toBe("audio/wav");
    await expect(
      readOriginalAudio(
        new Response(bytes, { headers: { "Content-Type": "text/html" } }),
        info,
        hash,
        new AbortController().signal,
      ),
    ).rejects.toThrow("형식");
    await expect(
      readOriginalAudio(
        new Response(bytes, { headers: { "Content-Type": "audio/wav" } }),
        info,
        "0".repeat(64),
        new AbortController().signal,
      ),
    ).rejects.toThrow("해시");
    await expect(
      readOriginalAudio(
        new Response(new Uint8Array(5), {
          headers: { "Content-Type": "audio/wav" },
        }),
        info,
        hash,
        new AbortController().signal,
      ),
    ).rejects.toThrow("크기");
    await expect(
      readOriginalAudio(
        new Response(new Uint8Array(3), {
          headers: { "Content-Type": "audio/wav" },
        }),
        info,
        hash,
        new AbortController().signal,
      ),
    ).rejects.toThrow("크기");
  });
  it("수신 중단과 브라우저 메모리 한도를 적용한다", async () => {
    const transfer = new AbortController();
    transfer.abort();
    await expect(
      readOriginalAudio(
        new Response(bytes, { headers: { "Content-Type": "audio/wav" } }),
        info,
        hash,
        transfer.signal,
      ),
    ).rejects.toBeDefined();
    expect(() =>
      validateAudioInfo({ ...info, size_bytes: 100 * 1024 * 1024 + 1 }, hash),
    ).toThrow("100MiB");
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
