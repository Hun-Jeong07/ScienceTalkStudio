import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import TranscriptEditor from "../components/TranscriptEditor";
import { api } from "../services/api";
import type { Transcript } from "../types";

vi.mock("../services/api", () => ({
  api: { originalAudio: vi.fn(), waveform: vi.fn() },
}));
const bytes = new Uint8Array([82, 73, 70, 70]);
const context = { project_id: "p1", job_id: "j1", run_id: "r1" };
const base = {
  speaker: "화자 미지정",
  original_text: "원문",
  candidates: [{ provider: "Cloudflare", text: "원문" }],
  agreement: "SINGLE_PROVIDER" as const,
  status: "NEEDS_REVIEW" as const,
  revision: 1,
  reviewed_by: null,
  reasons: [],
  timestamp_source: "provider",
};
const transcript: Transcript = {
  id: "r1",
  ...context,
  title: "synthetic.wav",
  mode: "live",
  source: {
    provider: "cloudflare",
    model: "test",
    source_sha256: bytesToHex(sha256(bytes)),
    result_sha256: "source-result",
  },
  audio: { format: "wav", duration_seconds: 10, size_bytes: 4 },
  segments: [
    { ...base, id: "s1", text: "첫째 발화", start_ms: 1000, end_ms: 2000 },
    { ...base, id: "s2", text: "둘째 발화", start_ms: 6000, end_ms: 9000 },
    { ...base, id: "s3", text: "시간 없는 발화", start_ms: null, end_ms: null },
  ],
  edits: [],
};
let current = 0,
  paused = true,
  ready = 0;
let play: ReturnType<typeof vi.spyOn>;
const response = () =>
  new Response(bytes, { headers: { "Content-Type": "audio/wav" } });
function open(writable = true) {
  return render(
    <TranscriptEditor
      transcript={{ ...transcript, writable }}
      context={context}
      setTranscript={() => {}}
      draftScope="firebase-u1-p1-j1-r1"
      onClose={() => {}}
    />,
  );
}
function element() {
  return document.querySelector("audio")!;
}
async function clickRow(text: string) {
  fireEvent.click(screen.getByRole("button", { name: new RegExp(text) }));
  await waitFor(() => expect(play).toHaveBeenCalled());
}
beforeEach(() => {
  vi.resetAllMocks();
  current = 0;
  paused = true;
  ready = 0;
  vi.mocked(api.originalAudio).mockImplementation(async () => response());
  vi.mocked(api.waveform).mockResolvedValue({
    version: 1,
    source_sha256: transcript.source!.source_sha256,
    duration_seconds: 10,
    peaks: [0, 0.5, 1, 0],
  });
  const NativeURL = URL;
  vi.stubGlobal(
    "URL",
    class extends NativeURL {
      static createObjectURL = vi.fn(() => "blob:original-test");
      static revokeObjectURL = vi.fn();
    },
  );
  vi.stubGlobal(
    "requestAnimationFrame",
    vi.fn(() => 1),
  );
  vi.stubGlobal("cancelAnimationFrame", vi.fn());
  vi.spyOn(HTMLMediaElement.prototype, "duration", "get").mockReturnValue(10);
  vi.spyOn(HTMLMediaElement.prototype, "readyState", "get").mockImplementation(
    () => ready,
  );
  vi.spyOn(HTMLMediaElement.prototype, "paused", "get").mockImplementation(
    () => paused,
  );
  vi.spyOn(HTMLMediaElement.prototype, "currentTime", "get").mockImplementation(
    () => current,
  );
  vi.spyOn(HTMLMediaElement.prototype, "currentTime", "set").mockImplementation(
    (value) => {
      current = value;
    },
  );
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(function (
    this: HTMLMediaElement,
  ) {
    if (this.getAttribute("src")) {
      ready = 1;
      queueMicrotask(() => this.dispatchEvent(new Event("loadedmetadata")));
    } else ready = 0;
  });
  play = vi
    .spyOn(HTMLMediaElement.prototype, "play")
    .mockImplementation(function (this: HTMLMediaElement) {
      if (paused) {
        paused = false;
        this.dispatchEvent(new Event("play"));
      }
      return Promise.resolve();
    });
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(function (
    this: HTMLMediaElement,
  ) {
    paused = true;
    this.dispatchEvent(new Event("pause"));
  });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("원본과 구간 재생", () => {
  it("선택 구간을 여러 번 반복하고 끄면 이번 구간 끝에서 정지한다", async () => {
    open();
    fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
    await waitFor(() => expect(play).toHaveBeenCalled());
    for (let i = 0; i < 3; i++) {
      act(() => {
        current = 2.1;
        fireEvent.timeUpdate(element());
      });
      expect(current).toBe(1);
      expect(paused).toBe(false);
    }
    expect(screen.getByText("구간 반복 중")).toBeInTheDocument();
    await clickRow("둘째 발화");
    expect(screen.getByRole("button", { name: /둘째 발화/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
    expect(
      screen.getByRole("button", { name: /첫째 발화/ }),
    ).not.toHaveAttribute("aria-current");
    act(() => {
      current = 9;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(6);
    fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
    act(() => {
      current = 9;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(9);
    expect(paused).toBe(true);
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
  });
  it("파일 끝에 닿은 구간도 반복하고 전체 재생·정지·잘못된 구간은 반복을 해제한다", async () => {
    open();
    fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
    await waitFor(() => expect(play).toHaveBeenCalled());
    act(() => {
      paused = true;
      current = 10;
      fireEvent.ended(element());
    });
    expect(current).toBe(1);
    expect(paused).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "처음부터 재생" }));
    expect(screen.getByRole("checkbox")).not.toBeChecked();
    await waitFor(() => expect(current).toBe(0));
    fireEvent.click(screen.getByRole("checkbox"));
    await waitFor(() => expect(current).toBe(1));
    fireEvent.click(screen.getByRole("button", { name: "정지" }));
    expect(screen.getByRole("checkbox")).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: /시간 없는 발화/ }));
    expect(screen.getByRole("checkbox")).toBeDisabled();
  });
  it("파형 이동은 재생/일시정지 상태를 유지하고 반복 제한을 해제한다", async () => {
    open();
    const seek = await screen.findByRole("slider", {
      name: "파형에서 재생 위치 이동",
    });
    expect(api.originalAudio).not.toHaveBeenCalled();
    fireEvent.change(seek, { target: { value: "4" } });
    await waitFor(() => expect(current).toBe(4));
    expect(paused).toBe(true);
    fireEvent.click(screen.getByRole("checkbox"));
    await waitFor(() => expect(paused).toBe(false));
    fireEvent.change(seek, { target: { value: "7" } });
    await waitFor(() => expect(current).toBe(7));
    expect(screen.getByRole("checkbox")).not.toBeChecked();
    expect(paused).toBe(false);
    expect(screen.getByText("원본 재생 중")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /첫째 발화/ }),
    ).not.toHaveAttribute("aria-current");
    act(() => {
      current = 9.1;
      fireEvent.timeUpdate(element());
    });
    expect(paused).toBe(false);
  });
  it("파형 실패는 음성 재생을 막지 않으며 파형만 다시 요청한다", async () => {
    vi.mocked(api.waveform).mockRejectedValueOnce(new Error("파형 오류"));
    open();
    expect(await screen.findByText("파형 오류")).toBeInTheDocument();
    await clickRow("첫째 발화");
    fireEvent.click(screen.getByRole("button", { name: "파형 다시 불러오기" }));
    expect(
      await screen.findByRole("slider", { name: "파형에서 재생 위치 이동" }),
    ).toBeInTheDocument();
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
  });
  it("기본 플레이어로 선택 구간 밖을 탐색하면 반복을 해제한다", async () => {
    open();
    fireEvent.click(screen.getByRole("checkbox"));
    await waitFor(() => expect(play).toHaveBeenCalled());
    act(() => {
      current = 5;
      fireEvent.seeking(element());
    });
    expect(screen.getByRole("checkbox")).not.toBeChecked();
    act(() => {
      current = 6;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(6);
    expect(paused).toBe(false);
  });
  it("다른 원본의 파형은 표시하지 않고 닫으면 파형 요청을 취소한다", async () => {
    vi.mocked(api.waveform).mockResolvedValueOnce({
      version: 1,
      source_sha256: "wrong",
      duration_seconds: 10,
      peaks: [1],
    });
    const view = open();
    expect(
      await screen.findByText("파형 정보를 확인할 수 없습니다."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("slider")).not.toBeInTheDocument();
    const signal = vi.mocked(api.waveform).mock.calls[0][1];
    view.unmount();
    expect(signal.aborted).toBe(true);
  });
  it("처음에는 음성을 받지 않고 발화 클릭 시 시작부터 끝까지만 재생한다", async () => {
    open();
    expect(api.originalAudio).not.toHaveBeenCalled();
    await clickRow("첫째 발화");
    expect(current).toBe(1);
    expect(paused).toBe(false);
    expect(screen.getByRole("button", { name: /첫째 발화/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
    act(() => {
      current = 2.1;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(2);
    expect(paused).toBe(true);
    expect(screen.getByText("구간 재생 완료")).toBeInTheDocument();
    await clickRow("둘째 발화");
    expect(current).toBe(6);
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
  });
  it("음성을 받는 중 다른 발화를 누르면 마지막 선택만 재생한다", async () => {
    let resolve!: (value: Response) => void;
    vi.mocked(api.originalAudio).mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done;
        }),
    );
    open();
    fireEvent.click(screen.getByRole("button", { name: /첫째 발화/ }));
    fireEvent.click(screen.getByRole("button", { name: /둘째 발화/ }));
    await act(async () => {
      resolve(response());
    });
    await waitFor(() => expect(play).toHaveBeenCalledTimes(1));
    expect(current).toBe(6);
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
  });
  it("원본 재생은 이전 구간의 끝에서 멈추지 않고 정지는 재생을 끝낸다", async () => {
    open();
    await clickRow("첫째 발화");
    fireEvent.click(screen.getByRole("button", { name: "처음부터 재생" }));
    await waitFor(() => expect(current).toBe(0));
    act(() => {
      current = 4;
      fireEvent.timeUpdate(element());
    });
    expect(paused).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "정지" }));
    expect(paused).toBe(true);
    expect(current).toBe(0);
    expect(screen.getByText("정지됨")).toBeInTheDocument();
  });
  it("시간 없는 발화는 편집 선택만 하고 음성을 임의 재생하지 않는다", () => {
    open();
    fireEvent.click(screen.getByRole("button", { name: /시간 없는 발화/ }));
    expect(api.originalAudio).not.toHaveBeenCalled();
    expect(play).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "시간 정보가 없는 발화",
    );
    expect(screen.getByLabelText("전사문")).toHaveValue("시간 없는 발화");
  });
  it("권한/서버 오류 후에 공개 URL로 우회하지 않고 사용자 재시도만 받는다", async () => {
    vi.mocked(api.originalAudio).mockRejectedValueOnce(
      new Error("관리자 승인 대기 중입니다."),
    );
    open();
    fireEvent.click(screen.getByRole("button", { name: /첫째 발화/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("승인 대기");
    expect(play).not.toHaveBeenCalled();
    await clickRow("첫째 발화");
    expect(api.originalAudio).toHaveBeenCalledTimes(2);
    expect(element().getAttribute("src")).toBe("blob:original-test");
  });
  it("잘못된 원본 해시는 재생하지 않는다", async () => {
    vi.mocked(api.originalAudio).mockResolvedValueOnce(
      new Response(new Uint8Array(4), {
        headers: { "Content-Type": "audio/wav" },
      }),
    );
    open();
    fireEvent.click(screen.getByRole("button", { name: /첫째 발화/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("해시");
    expect(play).not.toHaveBeenCalled();
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });
  it("닫을 때 재생과 Blob을 정리하며 받는 중인 요청도 중단한다", async () => {
    const view = open();
    await clickRow("첫째 발화");
    view.unmount();
    expect(paused).toBe(true);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:original-test");
    let resolve!: (value: Response) => void;
    vi.mocked(api.originalAudio).mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done;
        }),
    );
    const next = open();
    fireEvent.click(screen.getByRole("button", { name: /첫째 발화/ }));
    const signal = vi.mocked(api.originalAudio).mock.calls.at(-1)![1];
    next.unmount();
    expect(signal.aborted).toBe(true);
    await act(async () => {
      resolve(response());
    });
  });
  it("읽기 전용 사용자도 음성을 재생하고 브라우저 재생 거부를 안내받는다", async () => {
    play.mockRejectedValueOnce(new Error("NotAllowedError"));
    open(false);
    fireEvent.click(screen.getByRole("button", { name: /첫째 발화/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "다시 눌러주세요",
    );
    expect(screen.getByLabelText("전사문")).toBeDisabled();
    await clickRow("첫째 발화");
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
  });
  it("디코딩 오류 뒤 다시 요청할 수 있고 이전 Blob을 해제한다", async () => {
    open();
    await clickRow("첫째 발화");
    fireEvent.error(element());
    expect(screen.getByRole("alert")).toHaveTextContent("읽을 수 없습니다");
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:original-test");
    fireEvent.click(screen.getByRole("button", { name: /둘째 발화/ }));
    await waitFor(() => expect(api.originalAudio).toHaveBeenCalledTimes(2));
  });
});
