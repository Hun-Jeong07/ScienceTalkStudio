import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import AudioCoveragePanel from "../components/AudioCoveragePanel";
import { api } from "../services/api";
import type { AudioCoverage } from "../types/audio-coverage";
import type { Transcript } from "../types";
import { speechReport } from "./speech-fixture";

vi.mock("../services/api", () => ({ api: { audioCoverage: vi.fn() } }));

it("WebRTC 방식은 명시적 선택 뒤에만 요청하고 저장본 대조·경계 듣기를 연결한다", async () => {
  const play = vi.fn();
  vi.mocked(api.audioCoverage).mockResolvedValue({
    ...report,
    ...speechReport,
  });
  render(
    <AudioCoveragePanel
      context={context}
      transcript={transcript}
      disabled={false}
      onPlay={play}
    />,
  );
  fireEvent.change(screen.getByLabelText("분석 방식"), {
    target: { value: "webrtc_vad" },
  });
  expect(screen.queryByLabelText("소리 감도")).toBeNull();
  expect(api.audioCoverage).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "공백 후보 분석" }));
  await screen.findByText(/로컬 WebRTC VAD/);
  expect(api.audioCoverage).toHaveBeenCalledWith(
    context,
    -35,
    expect.any(AbortSignal),
    { method: "webrtc_vad", vad_mode: 1 },
  );
  fireEvent.click(
    screen.getByRole("button", { name: "1번 경계 듣기", hidden: true }),
  );
  expect(play).toHaveBeenCalledWith({ start_ms: 27000, end_ms: 28000 });
});

it("검출 기준이 다른 결과와 편집 중 늦은 응답은 버린다", async () => {
  vi.mocked(api.audioCoverage).mockResolvedValue({
    ...report,
    ...speechReport,
    vad_mode: 3,
  });
  const play = vi.fn();
  const view = render(
    <AudioCoveragePanel
      context={context}
      transcript={transcript}
      disabled={false}
      onPlay={play}
    />,
  );
  fireEvent.change(screen.getByLabelText("분석 방식"), {
    target: { value: "webrtc_vad" },
  });
  fireEvent.click(screen.getByRole("button", { name: "공백 후보 분석" }));
  await screen.findByRole("alert");
  let resolve!: (value: AudioCoverage) => void;
  vi.mocked(api.audioCoverage).mockImplementationOnce(
    () =>
      new Promise((r) => {
        resolve = r;
      }),
  );
  fireEvent.click(screen.getByRole("button", { name: "공백 후보 분석" }));
  const signal = vi.mocked(api.audioCoverage).mock.calls[1][2];
  view.rerender(
    <AudioCoveragePanel
      context={context}
      transcript={transcript}
      disabled
      onPlay={play}
    />,
  );
  expect(signal.aborted).toBe(true);
  await act(async () => resolve({ ...report, ...speechReport }));
  expect(screen.queryByText(/로컬 WebRTC VAD/)).toBeNull();
});
const context = { project_id: "p", job_id: "j", run_id: "r" };
const transcript: Transcript = {
  id: "r",
  title: "合成",
  mode: "live",
  edits: [],
  structure_revision: 2,
  source: {
    provider: "cloudflare",
    model: "test",
    source_sha256: "audio-hash",
    result_sha256: "result-hash",
  },
  segments: [
    {
      id: "a",
      text: "합성",
      original_text: "합성",
      speaker: "A",
      start_ms: 0,
      end_ms: 1000,
      revision: 3,
      status: "NEEDS_REVIEW",
      reviewed_by: null,
      agreement: "SINGLE_PROVIDER",
      candidates: [],
      reasons: [],
    },
  ],
};
const report: AudioCoverage = {
  version: 1,
  method: "rms_sound_intervals",
  source_sha256: "audio-hash",
  result_sha256: "result-hash",
  threshold_db: -35,
  window_ms: 20,
  minimum_silence_ms: 400,
  minimum_gap_ms: 300,
  duration_ms: 3000,
  structure_revision: 2,
  segment_revisions: { a: 3 },
  sound_interval_count: 2,
  unknown_time_count: 0,
  empty_text_count: 0,
  candidate_count: 1,
  candidate_duration_ms: 1000,
  candidates: [{ start_ms: 1500, end_ms: 2500 }],
  truncated: false,
};
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.audioCoverage).mockResolvedValue(report);
});
function open(disabled = false) {
  const play = vi.fn();
  const view = render(
    <AudioCoveragePanel
      context={context}
      transcript={transcript}
      disabled={disabled}
      onPlay={play}
    />,
  );
  fireEvent.click(screen.getByText("음성 공백 확인"));
  return { play, ...view };
}
async function analyze() {
  fireEvent.click(screen.getByRole("button", { name: "공백 후보 분석" }));
  await screen.findByText(/확인할 후보/);
}

it("명시적 분석에서만 요청하고 후보 듣기와 판정 한계를 연결한다", async () => {
  const { play } = open();
  expect(api.audioCoverage).not.toHaveBeenCalled();
  await analyze();
  expect(api.audioCoverage).toHaveBeenCalledWith(
    context,
    -35,
    expect.any(AbortSignal),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "0:01.5–0:02.5 공백 후보 듣기" }),
  );
  expect(play).toHaveBeenCalledWith({ start_ms: 1500, end_ms: 2500 });
  expect(screen.getByText(/발화 판정 아님/)).toBeInTheDocument();
});

it("감도 변경은 결과를 비우고 재분석 때 적용한다", async () => {
  open();
  await analyze();
  fireEvent.change(screen.getByRole("combobox", { name: "소리 감도" }), {
    target: { value: "-45" },
  });
  expect(screen.queryByText(/확인할 후보/)).not.toBeInTheDocument();
  expect(api.audioCoverage).toHaveBeenCalledTimes(1);
  vi.mocked(api.audioCoverage).mockResolvedValue({
    ...report,
    threshold_db: -45,
  });
  await analyze();
  expect(vi.mocked(api.audioCoverage).mock.calls[1][1]).toBe(-45);
});

it("시각/빈 전사 제외·전체 후보와 표시 한도를 명시하고 더 보여준다", async () => {
  const many = Array.from({ length: 12 }, (_, i) => ({
    start_ms: i * 1000,
    end_ms: i * 1000 + 500,
  }));
  vi.mocked(api.audioCoverage).mockResolvedValue({
    ...report,
    unknown_time_count: 1,
    empty_text_count: 2,
    candidate_count: 300,
    candidates: many,
    truncated: true,
  });
  open();
  await analyze();
  expect(
    screen.getAllByRole("button", { name: /공백 후보 듣기/ }),
  ).toHaveLength(10);
  expect(
    screen.getByText(/시각 없는 발화 1개 · 빈 전사문 2개/),
  ).toBeInTheDocument();
  expect(screen.getByText(/처음 200개/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "후보 더 보기" }));
  expect(
    screen.getAllByRole("button", { name: /공백 후보 듣기/ }),
  ).toHaveLength(12);
});

it.each([
  { source_sha256: "different" },
  { result_sha256: "different" },
  { structure_revision: 3 },
  { segment_revisions: { a: 4 } },
])("서버 스냅샷 불일치 %j는 재생 후보로 쓰지 않는다", async (change) => {
  vi.mocked(api.audioCoverage).mockResolvedValue({ ...report, ...change });
  open();
  fireEvent.click(screen.getByRole("button", { name: "공백 후보 분석" }));
  await screen.findByText(/저장본이 바뀌었습니다/);
  expect(
    screen.queryByRole("button", { name: /공백 후보 듣기/ }),
  ).not.toBeInTheDocument();
});

it("오류는 재시도하고 후보가 없다는 결과를 별도로 표시한다", async () => {
  vi.mocked(api.audioCoverage).mockRejectedValueOnce(
    new Error("다른 음성을 분석 중입니다."),
  );
  open();
  fireEvent.click(screen.getByRole("button", { name: "공백 후보 분석" }));
  await screen.findByRole("alert");
  vi.mocked(api.audioCoverage).mockResolvedValue({
    ...report,
    candidates: [],
    candidate_count: 0,
    candidate_duration_ms: 0,
  });
  fireEvent.click(screen.getByRole("button", { name: "공백 후보 분석" }));
  await screen.findByText("현재 기준에서 공백 후보가 없습니다.");
});

it("초안/구성 작업 중에는 분석을 막고 진행 중 요청도 중복하지 않는다", async () => {
  const view = open(true);
  expect(screen.getByRole("button", { name: "공백 후보 분석" })).toBeDisabled();
  view.unmount();
  let resolve!: (report: AudioCoverage) => void;
  vi.mocked(api.audioCoverage).mockImplementationOnce(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  open();
  fireEvent.click(screen.getByRole("button", { name: "공백 후보 분석" }));
  expect(screen.getByRole("button", { name: "분석 중…" })).toBeDisabled();
  expect(screen.getByRole("combobox", { name: "소리 감도" })).toBeDisabled();
  expect(api.audioCoverage).toHaveBeenCalledTimes(1);
  await act(async () => resolve(report));
});

it("저장본 변경으로 패널을 새로 열면 이전 요청을 중단하고 오래된 결과를 버린다", async () => {
  let resolve!: (report: AudioCoverage) => void;
  vi.mocked(api.audioCoverage).mockImplementationOnce(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const view = open();
  fireEvent.click(screen.getByRole("button", { name: "공백 후보 분석" }));
  const signal = vi.mocked(api.audioCoverage).mock.calls[0][2];
  view.unmount();
  expect(signal.aborted).toBe(true);
  open();
  await act(async () => resolve(report));
  expect(screen.queryByText(/확인할 후보/)).not.toBeInTheDocument();
});
