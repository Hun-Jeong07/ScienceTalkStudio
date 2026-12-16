import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import ClovaImportPanel from "../features/uploads/ClovaImportPanel";
import { api } from "../services/api";

vi.mock("../services/api", () => ({
  api: {
    previewClovaImport: vi.fn(),
    confirmClovaImport: vi.fn(),
  },
}));

const context = { project_id: "p", job_id: "j", run_id: "r" };
const preview = {
  adapter_version: "clova-note-contents-bcd-v1",
  workbook_sha256: "a".repeat(64),
  source_audio_sha256: "b".repeat(64),
  sheets: [{
    name: "Contents", utterance_count: 377, speaker_count: 10,
    first_start_ms: 0, last_start_ms: 2_977_000, within_audio_duration: true,
  }],
};

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.previewClovaImport).mockResolvedValue(preview);
  vi.mocked(api.confirmClovaImport).mockResolvedValue({} as never);
});

it("previews the confirmed sample structure and requires same-recording confirmation", async () => {
  const onImported = vi.fn().mockResolvedValue(undefined);
  render(<ClovaImportPanel context={context} onImported={onImported} />);
  fireEvent.click(screen.getByText("클로바노트 엑셀 결과 추가"));
  const file = new File(["synthetic"], "clova.xlsx", {
    type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  });
  fireEvent.change(screen.getByLabelText("클로바노트 .xlsx"), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: "엑셀 구조 확인" }));
  expect(await screen.findByText(/발화 377개 · 화자 10명/)).toBeInTheDocument();
  const save = screen.getByRole("button", { name: "세 번째 전사 결과로 저장" });
  expect(save).toBeDisabled();
  fireEvent.click(screen.getByLabelText(/같은 녹음임을 확인/));
  fireEvent.click(save);
  await waitFor(() => expect(api.confirmClovaImport).toHaveBeenCalledWith(context, file, preview, "Contents"));
  expect(onImported).toHaveBeenCalled();
  expect(await screen.findByText("클로바노트 원본과 정규화 결과를 세 번째 전사 결과로 저장했습니다.", { selector: "p" })).toBeInTheDocument();
});
