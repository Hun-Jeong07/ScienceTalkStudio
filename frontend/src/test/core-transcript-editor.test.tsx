import { useState } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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
      speaker: "발화자 1", text: "나는 과학을 잘해 응 그래", original_text: "나는 과학을 잘해 응 그래",
      candidates: [
        { provider: "Cloudflare Whisper", text: "나는 과학을 잘해 응 그래" },
        { provider: "Google STT V2", text: "나는 과학을 잘해. 응 그래." },
        { provider: "OpenRouter Qwen", text: "나는 과학을 잘해 응 그래" },
      ],
      agreement: "PARTIAL_AGREEMENT", status: "NEEDS_REVIEW", revision: 1, reviewed_by: null, reasons: [],
    },
    {
      id: "v2", start_ms: 5000, end_ms: 7000, timestamp_source: "provider",
      speaker: "발화자 1", text: "다음 말", original_text: "다음 말",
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
  vi.resetAllMocks();
  vi.mocked(api.saveRunSegment).mockImplementation(async (_run, id, draft) => ({
    ...original.segments.find((segment) => segment.id === id)!, ...draft, revision: draft.revision + 1,
  }));
});

it("shows consensus labels and selects one provider candidate", () => {
  render(<Harness />);
  expect(screen.getByText("2개 모델 일치")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /Google STT V2/ }));
  expect(screen.getByLabelText("최종 발화문")).toHaveValue("나는 과학을 잘해. 응 그래.");
});

it("renames every utterance with the same speaker label", async () => {
  vi.mocked(api.renameRunSpeaker).mockResolvedValue({
    ...original,
    segments: original.segments.map((segment) => ({ ...segment, speaker: "교사", revision: segment.revision + 1 })),
  });
  render(<Harness />);
  fireEvent.doubleClick(screen.getByRole("button", { name: /더블클릭해 전체 이름 변경/ }));
  fireEvent.change(screen.getByLabelText("화자 이름"), { target: { value: "교사" } });
  fireEvent.click(screen.getByRole("button", { name: "전체 변경" }));
  await waitFor(() => expect(api.renameRunSpeaker).toHaveBeenCalledWith(context, expect.objectContaining({
    from_speaker: "발화자 1", to_speaker: "교사", segment_revisions: { v1: 1, v2: 2 },
  })));
  expect(await screen.findByText(/같은 화자의 발화 2개/)).toBeInTheDocument();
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
