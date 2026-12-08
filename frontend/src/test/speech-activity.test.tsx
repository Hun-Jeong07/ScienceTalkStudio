import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import AudioMetadata from "../components/AudioMetadata";
import SpeechActivityResults from "../components/SpeechActivityResults";
import SpeechAnalysisPanel from "../features/uploads/SpeechAnalysisPanel";
import { speechJob, speechReport } from "./speech-fixture";
import { api } from "../services/api";
import type { SpeechActivityReport } from "../types/audio-coverage";

const player = vi.hoisted(() => ({ playRange: vi.fn(), mounted: vi.fn() }));
vi.mock("../services/api", () => ({ api: { speechActivity: vi.fn() } }));
vi.mock("../components/OriginalAudio", async () => {
  const { forwardRef, useImperativeHandle } = await import("react");
  return {
    default: forwardRef(function Player(
      props: { context: { project_id: string; job_id: string } },
      ref,
    ) {
      useImperativeHandle(ref, () => ({ playRange: player.playRange }));
      player.mounted(props);
      return <div>보호된 원본 재생기</div>;
    }),
  };
});
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.speechActivity).mockResolvedValue(
    structuredClone(speechReport),
  );
});
async function open() {
  const view = render(<SpeechAnalysisPanel job={speechJob} />);
  fireEvent.click(
    screen.getByText("전사 전처리 도움 · 원본 듣기·발화 분석"),
  );
  await screen.findByRole("button", { name: "로컬 발화 분석" });
  return view;
}

it("비트레이트·참여 인원을 구분하며 채널 수로 인원을 추정하지 않는다", () => {
  const view = render(
    <AudioMetadata
      audio={{
        ...speechJob.audio!,
        size_bytes: speechJob.size_bytes,
        participant_count: 4,
      }}
    />,
  );
  expect(
    screen.getByText(/오디오 스트림 비트레이트: 256.00 kbps/),
  ).toBeInTheDocument();
  expect(
    screen.getByText(/파일 전체 평균 비트레이트: 256.00 kbps/),
  ).toBeInTheDocument();
  expect(screen.getByText("기록한 참여 인원: 4명")).toBeInTheDocument();
  view.rerender(
    <AudioMetadata
      audio={{
        format: "mp3",
        duration_seconds: 1,
        size_bytes: 100,
        channels: 2,
      }}
    />,
  );
  expect(screen.getByText("기록한 참여 인원: 미상")).toBeInTheDocument();
  expect(
    screen.getByText("오디오 스트림 비트레이트: 미상"),
  ).toBeInTheDocument();
});
it("닫힌 분석 화면은 요청·재생기를 만들지 않고 수동 분석에서만 모델을 부른다", async () => {
  render(<SpeechAnalysisPanel job={speechJob} />);
  expect(api.speechActivity).not.toHaveBeenCalled();
  expect(player.mounted).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByText("전사 전처리 도움 · 원본 듣기·발화 분석"),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "로컬 발화 분석" }),
  );
  await screen.findByText("발화 후보 2개 · 로컬 분석 완료");
  expect(api.speechActivity).toHaveBeenCalledWith(
    { project_id: "p", job_id: "j" },
    1,
    expect.any(AbortSignal),
  );
  expect(player.mounted).not.toHaveBeenCalled();
});
it("분석 전에도 원본을 듣고 결과의 경계를 같은 보호된 재생기에 전달한다", async () => {
  await open();
  fireEvent.click(screen.getByRole("button", { name: "이 녹음 듣기" }));
  await waitFor(() =>
    expect(player.playRange).toHaveBeenCalledWith({
      start_ms: 0,
      end_ms: 60000,
    }),
  );
  expect(player.mounted.mock.calls[0][0].context).toEqual({
    project_id: "p",
    job_id: "j",
  });
  fireEvent.click(screen.getByRole("button", { name: "로컬 발화 분석" }));
  await screen.findByText(/로컬 분석 완료/);
  fireEvent.click(
    screen.getByRole("button", { name: "1번 경계 듣기", hidden: true }),
  );
  expect(player.playRange).toHaveBeenLastCalledWith({
    start_ms: 27000,
    end_ms: 28000,
  });
});
it.each(["source_sha256", "job_id", "project_id", "vad_mode"])(
  "다른 음성·요청 기준의 결과는 표시하지 않는다: %s",
  async (key) => {
    vi.mocked(api.speechActivity).mockResolvedValue({
      ...speechReport,
      [key]: key === "vad_mode" ? 3 : "wrong",
    });
    await open();
    fireEvent.click(screen.getByRole("button", { name: "로컬 발화 분석" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "출처나 분석 기준",
    );
    expect(screen.queryByText(/로컬 분석 완료/)).toBeNull();
  },
);
it("취소 후 늦은 응답을 버리고 새 모드로 수동 재분석한다", async () => {
  let resolve!: (value: SpeechActivityReport) => void;
  vi.mocked(api.speechActivity).mockImplementationOnce(
    () =>
      new Promise((r) => {
        resolve = r;
      }),
  );
  await open();
  fireEvent.click(screen.getByRole("button", { name: "로컬 발화 분석" }));
  const signal = vi.mocked(api.speechActivity).mock.calls[0][2];
  fireEvent.click(screen.getByRole("button", { name: "분석 응답 취소" }));
  expect(signal.aborted).toBe(true);
  await act(async () => resolve(speechReport));
  expect(screen.queryByText(/로컬 분석 완료/)).toBeNull();
  fireEvent.change(screen.getByLabelText("발화 검출 기준"), {
    target: { value: "3" },
  });
  vi.mocked(api.speechActivity).mockResolvedValue({
    ...speechReport,
    vad_mode: 3,
  });
  fireEvent.click(screen.getByRole("button", { name: "로컬 발화 분석" }));
  await screen.findByText(/로컬 분석 완료/);
  expect(vi.mocked(api.speechActivity).mock.calls[1][1]).toBe(3);
});
it("모드 변경과 닫기는 오래된 결과·요청을 정리한다", async () => {
  const view = await open();
  fireEvent.click(screen.getByRole("button", { name: "로컬 발화 분석" }));
  await screen.findByText(/로컬 분석 완료/);
  fireEvent.change(screen.getByLabelText("발화 검출 기준"), {
    target: { value: "0" },
  });
  expect(screen.queryByText(/로컬 분석 완료/)).toBeNull();
  vi.mocked(api.speechActivity).mockImplementationOnce(
    () => new Promise(() => {}),
  );
  fireEvent.click(screen.getByRole("button", { name: "로컬 발화 분석" }));
  const signal = vi.mocked(api.speechActivity).mock.calls[1][2];
  view.unmount();
  expect(signal.aborted).toBe(true);
});
it("구간 목록은 듣기·더 보기·불확실성을 보존한다", () => {
  const play = vi.fn();
  const intervals = Array.from(
    { length: 12 },
    (_, i) => [i * 1000, i * 1000 + 500] as [number, number],
  );
  render(
    <SpeechActivityResults
      data={{
        ...speechReport,
        voice_intervals: intervals,
        voice_intervals_truncated: true,
      }}
      disabled={false}
      onPlay={play}
    />,
  );
  expect(
    screen.getAllByRole("button", { name: /발화 후보 듣기/, hidden: true }),
  ).toHaveLength(10);
  fireEvent.click(
    screen.getByRole("button", { name: "발화 후보 더 보기", hidden: true }),
  );
  expect(
    screen.getAllByRole("button", { name: /발화 후보 듣기/, hidden: true }),
  ).toHaveLength(12);
  expect(
    screen.getByText(/실제 ASR에 적용하지 않았습니다/),
  ).toBeInTheDocument();
});
