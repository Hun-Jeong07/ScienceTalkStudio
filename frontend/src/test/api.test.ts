import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../services/api";
import { setTokenProvider } from "../services/auth-token";
afterEach(() => {
  vi.unstubAllGlobals();
  setTokenProvider(async () => null);
});
describe("인증 API 요청", () => {
  it("발화 분석은 모드와 취소 신호만 보내고 음성·전사문을 보내지 않는다", async () => {
    setTokenProvider(async () => "verified");
    const fetch = vi
      .fn()
      .mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    const controller = new AbortController();
    await api.speechActivity(
      { project_id: "p", job_id: "j" },
      2,
      controller.signal,
    );
    expect(fetch.mock.calls[0][0]).toContain("/jobs/j/speech-analysis");
    expect(fetch.mock.calls[0][1]).toMatchObject({
      method: "POST",
      body: JSON.stringify({ vad_mode: 2 }),
      signal: controller.signal,
      headers: { Authorization: "Bearer verified" },
    });
  });
  it("전사 시각 대조는 기본 RMS 요청을 보존하고 VAD 선택만 추가한다", async () => {
    setTokenProvider(async () => "verified");
    const fetch = vi
      .fn()
      .mockImplementation(() =>
        Promise.resolve(new Response("{}", { status: 200 })),
      );
    vi.stubGlobal("fetch", fetch);
    const controller = new AbortController();
    const context = { project_id: "p", job_id: "j", run_id: "r" };
    await api.audioCoverage(context, -35, controller.signal);
    await api.audioCoverage(context, -35, controller.signal, {
      method: "webrtc_vad",
      vad_mode: 1,
    });
    expect(fetch.mock.calls[0][1].body).toBe(
      JSON.stringify({ threshold_db: -35 }),
    );
    expect(fetch.mock.calls[1][1].body).toBe(
      JSON.stringify({ threshold_db: -35, method: "webrtc_vad", vad_mode: 1 }),
    );
  });
  it("관리자 사용량 페이지는 인증·취소 신호와 인코딩한 커서를 보낸다", async () => {
    setTokenProvider(async () => "verified");
    const fetch = vi
      .fn()
      .mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    const controller = new AbortController();
    await api.operationsPage("jobs", "a+b/=", controller.signal);
    expect(fetch.mock.calls[0][0]).toContain(
      "/admin/operations/pages?kind=jobs&cursor=a%2Bb%2F%3D",
    );
    expect(fetch.mock.calls[0][1]).toMatchObject({
      signal: controller.signal,
      headers: { Authorization: "Bearer verified" },
    });
  });
  it("예상량 조회는 음성이나 전사문을 보내지 않는 인증 GET이다", async () => {
    setTokenProvider(async () => "verified");
    const fetch = vi
      .fn()
      .mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    await api.cloudflareEstimate({ project_id: "p", id: "j" });
    expect(fetch.mock.calls[0][0]).toContain(
      "/projects/p/jobs/j/cloudflare-estimate",
    );
    expect(fetch.mock.calls[0][1].body).toBeUndefined();
    expect(fetch.mock.calls[0][1].headers.Authorization).toBe(
      "Bearer verified",
    );
  });
  it("용어 확인에는 인증·필터·취소 신호만 보내고 전사문을 보내지 않는다", async () => {
    setTokenProvider(async () => "verified");
    const fetch = vi
      .fn()
      .mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    const controller = new AbortController();
    const options = { query: "질량", offset: 20, limit: 20 };
    await api.matchScienceTerms(
      { project_id: "p", job_id: "j", run_id: "r" },
      options,
      controller.signal,
    );
    expect(fetch.mock.calls[0][0]).toContain("/transcript/science-terms");
    expect(fetch.mock.calls[0][1]).toMatchObject({
      method: "POST",
      body: JSON.stringify(options),
      signal: controller.signal,
      headers: { Authorization: "Bearer verified" },
    });
  });
  it("Kiwi 통계에는 설정과 인증·취소 신호만 보내고 전사문은 보내지 않는다", async () => {
    setTokenProvider(async () => "verified");
    const fetch = vi
      .fn()
      .mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    const controller = new AbortController();
    const options = {
      profile: "nouns" as const,
      tfidf_unit: "speaker" as const,
      include_numbers: true,
      stopwords: ["질량"],
    };
    await api.termStatistics(
      { project_id: "p", job_id: "j", run_id: "r" },
      options,
      controller.signal,
    );
    expect(fetch.mock.calls[0][0]).toContain("/transcript/term-statistics");
    expect(fetch.mock.calls[0][1]).toMatchObject({
      method: "POST",
      body: JSON.stringify(options),
      signal: controller.signal,
      headers: { Authorization: "Bearer verified" },
    });
  });
  it("ID Token을 헤더에 보내고 만료 시 한 번만 갱신한다", async () => {
    const token = vi.fn(async (force = false) =>
      force ? "renewed" : "initial",
    );
    setTokenProvider(token);
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "expired" }), { status: 401 }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ uid: "verified" }), { status: 200 }),
      );
    vi.stubGlobal("fetch", fetch);
    expect(await api.me()).toEqual({ uid: "verified" });
    expect(token.mock.calls).toEqual([[false], [true]]);
    expect(fetch.mock.calls[1][1].headers.Authorization).toBe("Bearer renewed");
  });
  it("갱신 후에도 401이면 세션 만료를 알린다", async () => {
    setTokenProvider(async () => "invalid");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(() =>
        Promise.resolve(
          new Response(JSON.stringify({ detail: "로그인 만료" }), {
            status: 401,
          }),
        ),
      ),
    );
    const expired = vi.fn();
    window.addEventListener("sciencetalk:unauthorized", expired);
    await expect(api.me()).rejects.toThrow("로그인 만료");
    expect(expired).toHaveBeenCalledTimes(1);
    window.removeEventListener("sciencetalk:unauthorized", expired);
  });
  it("승인 대기 403을 로그인 만료로 처리하지 않는다", async () => {
    setTokenProvider(async () => "valid");
    const fetch = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: "관리자 승인 대기 중입니다." }), {
        status: 403,
      }),
    );
    vi.stubGlobal("fetch", fetch);
    await expect(api.projects()).rejects.toThrow("관리자 승인 대기");
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});

it("선택 분할의 예상량과 접수는 같은 모드·해시를 보내고 기본 요청은 유지한다", async () => {
  const fetch = vi
    .fn()
    .mockImplementation(() =>
      Promise.resolve(new Response("{}", { status: 200 })),
    );
  vi.stubGlobal("fetch", fetch);
  const job = { project_id: "p", id: "j" } as import("../types").AudioJob;
  const selection = {
    segmentation_strategy: "webrtc_boundary" as const,
    vad_mode: 2,
    plan_sha256: "a".repeat(64),
  };
  await api.cloudflareEstimate(job, undefined, selection);
  expect(fetch.mock.calls[0][0]).toContain(
    "cloudflare-estimate?segmentation_strategy=webrtc_boundary&vad_mode=2",
  );
  await api.createCloudflareRun(job, "request-id", selection);
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({
    request_id: "request-id",
    consent: "cloudflare_authorized_non_student",
    ...selection,
  });
  await api.createCloudflareRun(job, "fixed-id");
  expect(JSON.parse(fetch.mock.calls[2][1].body)).toEqual({
    request_id: "fixed-id",
    consent: "cloudflare_authorized_non_student",
  });
});
