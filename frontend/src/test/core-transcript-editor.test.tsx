import { useState } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import CoreTranscriptEditor from "../components/CoreTranscriptEditor";
import { api } from "../services/api";
import type { Transcript } from "../types";

vi.mock("../services/api", () => ({
  api: {
    originalAudio: vi.fn(),
    saveRunSegment: vi.fn(),
    splitSegment: vi.fn(),
    renameRunSpeaker: vi.fn(),
    downloadRun: vi.fn(),
  },
}));

const context = { project_id: "p", job_id: "j", run_id: "r" };
const original: Transcript = {
  id: "r",
  title: "토론.mp3",
  mode: "live",
  writable: true,
  structure_revision: 4,
  source: { provider: "consensus", model: "three-asr-consensus-v1", source_sha256: "a".repeat(64), result_sha256: "b".repeat(64) },
  audio: { format: "mp3", duration_seconds: 20, size_bytes: 100 },
  edits: [],
  segments: [
    {
      id: "v1", start_ms: 1000, end_ms: 5000, timestamp_source: "provider",
      speaker_id: "google:1", speaker: "발화자 1", text: "나는 과학을 잘해 응 그래", original_text: "나는 과학을 잘해 응 그래",
      candidates: [
        { provider: "Cloudflare Whisper", text: "나는 과학을 잘해 응 그래" },
        { provider: "Google STT V2", text: "나는 과학을 잘해. 응 그래." },
        { provider: "OpenRouter Qwen", text: "나는 과학을 잘해 응 그래" },
      ],
      agreement: "PARTIAL_AGREEMENT", status: "NEEDS_REVIEW", revision: 1, reviewed_by: null, reasons: [],
      alignment_confidence: "MEDIUM",
      agreement_evidence: { exact_text_support: 3, represented_providers: 4, successful_providers: 4, majority_is_not_ground_truth: true },
    },
    {
      id: "v2", start_ms: 5000, end_ms: 7000, timestamp_source: "provider",
      speaker_id: "google:1", speaker: "발화자 1", text: "다음 말", original_text: "다음 말",
      candidates: [{ provider: "Cloudflare Whisper", text: "다음 말" }],
      agreement: "DISAGREEMENT", status: "NEEDS_REVIEW", revision: 2, reviewed_by: null, reasons: [],
    },
  ],
};

function Harness() {
  const [transcript, setTranscript] = useState(original);
  return <CoreTranscriptEditor transcript={transcript} setTranscript={setTranscript} context={context} onClose={() => {}} />;
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.resetAllMocks();
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  vi.mocked(api.saveRunSegment).mockImplementation(async (_run, id, draft) => ({
    ...original.segments.find((segment) => segment.id === id)!, ...draft, revision: draft.revision + 1,
  }));
});

it("shows agreement labels and selects one provider candidate", () => {
  render(<Harness />);
  expect(screen.getByText("3/4개 결과 일치")).toBeInTheDocument();
  expect(screen.getByText("정렬 확인 권장")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /Google STT V2/ }));
  expect(screen.getByLabelText("최종 발화문")).toHaveValue("나는 과학을 잘해. 응 그래.");
});

it("plays utterances through the authenticated same-origin Range URL", async () => {
  const audioUrl = "/__private_audio/p/j";
  vi.mocked(api.originalAudio).mockResolvedValue(audioUrl);
  const play = vi
    .spyOn(HTMLMediaElement.prototype, "play")
    .mockResolvedValue();
  render(<Harness />);
  fireEvent.click(
    within(screen.getByRole("list", { name: "통합 전사 발화" })).getByRole(
      "button",
      { name: /나는 과학을 잘해 응 그래/ },
    ),
  );
  await waitFor(() =>
    expect(document.querySelector("audio")?.getAttribute("src")).toBe(audioUrl),
  );
  expect(api.originalAudio).toHaveBeenCalledWith(
    context,
    expect.any(AbortSignal),
  );
  expect(play).toHaveBeenCalled();
});

it("stops media and releases its source when the editor unmounts", async () => {
  vi.mocked(api.originalAudio).mockResolvedValue("/__private_audio/p/j");
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
  const pause = vi.mocked(HTMLMediaElement.prototype.pause);
  const load = vi.mocked(HTMLMediaElement.prototype.load);
  const view = render(<Harness />);
  fireEvent.click(
    within(screen.getByRole("list", { name: "통합 전사 발화" })).getByRole(
      "button",
      { name: /나는 과학을 잘해 응 그래/ },
    ),
  );
  const element = document.querySelector("audio")!;
  await waitFor(() => expect(element.getAttribute("src")).toBe("/__private_audio/p/j"));

  view.unmount();

  expect(pause).toHaveBeenCalled();
  expect(load).toHaveBeenCalled();
  expect(element.getAttribute("src")).toBeNull();
});

it("renames every utterance with the same speaker label", async () => {
  vi.mocked(api.renameRunSpeaker)
    .mockResolvedValueOnce({
      ...original,
      segments: original.segments.map((segment) => ({ ...segment, speaker: "교사", revision: segment.revision + 1 })),
    })
    .mockResolvedValueOnce(original);
  render(<Harness />);
  fireEvent.doubleClick(screen.getByRole("button", { name: /더블클릭해 전체 이름 변경/ }));
  fireEvent.change(screen.getByLabelText("화자 이름"), { target: { value: "교사" } });
  fireEvent.click(screen.getByRole("button", { name: "전체 변경" }));
  await waitFor(() => expect(api.renameRunSpeaker).toHaveBeenCalledWith(context, expect.objectContaining({
    speaker_id: "google:1", from_speaker: "발화자 1", to_speaker: "교사", segment_revisions: { v1: 1, v2: 2 },
  })));
  expect(await screen.findByText(/같은 화자의 발화 2개/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "이름 변경 되돌리기" }));
  await waitFor(() => expect(api.renameRunSpeaker).toHaveBeenLastCalledWith(context, expect.objectContaining({
    speaker_id: "google:1", from_speaker: "교사", to_speaker: "발화자 1", segment_revisions: { v1: 2, v2: 3 },
  })));
  expect(await screen.findByText("발화자 이름 변경을 되돌렸습니다.")).toBeInTheDocument();
});

it("saves the draft then splits at the Enter cursor", async () => {
  vi.mocked(api.splitSegment).mockResolvedValue({
    operation_id: "op", selected_segment_id: "a",
    transcript: { ...original, structure_revision: 5, segments: [{ ...original.segments[0], id: "a", text: "나는 과학을 잘해", end_ms: 3500 }] },
  });
  render(<Harness />);
  const textarea = screen.getByLabelText("최종 발화문") as HTMLTextAreaElement;
  const offset = "나는 과학을 잘해".length;
  textarea.setSelectionRange(offset, offset);
  fireEvent.keyDown(textarea, { key: "Enter" });
  await waitFor(() => expect(api.splitSegment).toHaveBeenCalledWith(context, expect.objectContaining({
    segment_id: "v1", revision: 1, structure_revision: 4, text_offset: offset,
  })));
  expect(screen.getByText(/Enter 위치에서 두 발화/)).toBeInTheDocument();
});
