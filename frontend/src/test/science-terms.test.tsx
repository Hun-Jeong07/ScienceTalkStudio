import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import ScienceTermsAdmin from "../features/admin/ScienceTermsAdmin";
import ScienceTermsPanel from "../components/ScienceTermsPanel";
import { api } from "../services/api";
import { researchTranscript } from "./research-fixture";
import type {
  ScienceCatalog,
  ScienceMatches,
  ScienceTerm,
} from "../types/science-terms";

vi.mock("../services/api", () => ({
  api: {
    scienceCatalog: vi.fn(),
    previewScienceCatalog: vi.fn(),
    importScienceCatalog: vi.fn(),
    restoreScienceCatalog: vi.fn(),
    scienceCatalogHistory: vi.fn(),
    scienceCatalogVersion: vi.fn(),
    downloadScienceCatalog: vi.fn(),
    matchScienceTerms: vi.fn(),
  },
}));
const context = { project_id: "p", job_id: "j", run_id: "r" };
const source = {
  title: "합성 검증 자료",
  url: "https://example.invalid/terms",
  version: "test-1",
  usagePermission: "자동 검증용 합성 자료",
  rightsConfirmed: true,
};
const term: ScienceTerm = {
  term: "질량",
  normalizedTerm: "",
  subjectArea: "합성",
  schoolLevel: "",
  grade: "",
  curriculumCode: "",
  relatedTerms: [],
  source: "",
  version: "",
};
const catalog: ScienceCatalog = {
  revision: 1,
  version_id: "v1",
  term_count: 1,
  source,
  terms: [term],
};
const preview = {
  terms: [term],
  source,
  preview_sha256: "a".repeat(64),
  preview_token: "b".repeat(64),
  expected_revision: 0,
  term_count: 1,
  added: 1,
  removed: 0,
  changed: 0,
};
const report: ScienceMatches = {
  ...context,
  catalog,
  query: "",
  matched_terms: [
    {
      term: "질량",
      saved_occurrences: 2,
      original_occurrences: 0,
      matched_segments: 1,
    },
  ],
  items: [
    {
      segment_id: "a",
      entry: term,
      saved_occurrences: 2,
      original_occurrences: 0,
      spans: [
        { start: 3, end: 5 },
        { start: 6, end: 8 },
      ],
      spans_limited: false,
      status: "REVIEWED",
      manually_added: false,
    },
  ],
  total: 1,
  offset: 0,
  limit: 20,
  next_offset: null,
  source_sha256: "audio",
  result_sha256: "result",
  structure_revision: 1,
  segment_revisions: { a: 1, b: 1, c: 1 },
  scope: "active_server_saved",
  method: "literal_case_sensitive_nonoverlapping_term_only",
  complete_counts: true,
};
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.scienceCatalog).mockResolvedValue(structuredClone(catalog));
  vi.mocked(api.previewScienceCatalog).mockResolvedValue(
    structuredClone(preview),
  );
  vi.mocked(api.importScienceCatalog).mockResolvedValue({
    revision: 1,
    version_id: "v1",
    term_count: 1,
    operation: "IMPORT",
  });
  vi.mocked(api.matchScienceTerms).mockResolvedValue(structuredClone(report));
});
async function chooseFile(
  text = JSON.stringify({ source, terms: [term] }),
  name = "synthetic.json",
) {
  const file = new File([text], name, { type: "application/json" });
  Object.defineProperty(file, "arrayBuffer", {
    value: async () => new TextEncoder().encode(text).buffer,
  });
  fireEvent.change(screen.getByLabelText("용어 CSV/JSON"), {
    target: { files: [file] },
  });
  await waitFor(() =>
    expect(screen.getByLabelText("자료명")).toHaveValue(source.title),
  );
}
async function prepare() {
  await chooseFile();
  fireEvent.click(screen.getByLabelText("자료 사용 권한을 확인했습니다"));
  fireEvent.click(screen.getByRole("button", { name: "용어 자료 미리보기" }));
  await screen.findByRole("region", { name: "용어 자료 미리보기" });
}
function panel(disabled = false) {
  const onNavigate = vi.fn(),
    onPlay = vi.fn();
  return {
    ...render(
      <ScienceTermsPanel
        context={context}
        transcript={researchTranscript}
        disabled={disabled}
        onNavigate={onNavigate}
        onPlay={onPlay}
      />,
    ),
    onNavigate,
    onPlay,
  };
}

it("관리 화면은 요청 없이 열리고 내보낸 파일의 권한도 다시 확인해야 미리 볼 수 있다", async () => {
  render(<ScienceTermsAdmin />);
  expect(api.scienceCatalog).not.toHaveBeenCalled();
  await chooseFile();
  expect(
    screen.getByLabelText("자료 사용 권한을 확인했습니다"),
  ).not.toBeChecked();
  expect(
    screen.getByRole("button", { name: "용어 자료 미리보기" }),
  ).toBeDisabled();
  fireEvent.click(screen.getByLabelText("자료 사용 권한을 확인했습니다"));
  fireEvent.click(screen.getByRole("button", { name: "용어 자료 미리보기" }));
  await screen.findByRole("region", { name: "용어 자료 미리보기" });
  expect(api.importScienceCatalog).not.toHaveBeenCalled();
  expect(api.previewScienceCatalog).toHaveBeenCalledWith(
    expect.objectContaining({ source }),
  );
  fireEvent.change(screen.getByLabelText("자료 버전"), {
    target: { value: "test-2" },
  });
  expect(
    screen.queryByRole("region", { name: "용어 자료 미리보기" }),
  ).toBeNull();
});
it("응답이 유실된 저장 재시도는 같은 요청 ID를 쓰며 성공 후 현재 목록을 읽는다", async () => {
  vi.mocked(api.importScienceCatalog).mockRejectedValueOnce(
    new Error("연결이 끊겼습니다"),
  );
  render(<ScienceTermsAdmin />);
  await prepare();
  fireEvent.click(screen.getByRole("button", { name: "용어 자료 저장" }));
  await screen.findByRole("alert");
  fireEvent.click(screen.getByRole("button", { name: "용어 자료 저장" }));
  await screen.findByText("용어 자료 v1 저장 완료 · 1개");
  const calls = vi.mocked(api.importScienceCatalog).mock.calls;
  expect(calls).toHaveLength(2);
  expect(calls[0][0]).toEqual(calls[1][0]);
  expect(calls[0][0].request_id).toMatch(/^[a-f0-9-]{36}$/);
  expect(api.scienceCatalog).toHaveBeenCalledTimes(1);
  expect(
    screen.queryByRole("region", { name: "용어 자료 미리보기" }),
  ).toBeNull();
});
it("기존 목록 교체는 확인을 요구하고 저장 충돌은 미리보기를 유지한다", async () => {
  vi.mocked(api.previewScienceCatalog).mockResolvedValue({
    ...preview,
    expected_revision: 1,
  });
  vi.mocked(api.importScienceCatalog).mockRejectedValue(
    new Error("최신 자료로 다시 미리보기 하세요"),
  );
  render(<ScienceTermsAdmin />);
  await prepare();
  expect(screen.getByRole("button", { name: "용어 자료 저장" })).toBeDisabled();
  fireEvent.click(
    screen.getByLabelText(
      "이 자료로 현재 목록을 바꿉니다. 이전 버전은 보존됩니다.",
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "용어 자료 저장" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("다시 미리보기");
  expect(
    screen.getByRole("region", { name: "용어 자료 미리보기" }),
  ).toBeInTheDocument();
});
it("빈 현재 자료를 명시하고 버전 이력에서 확인한 자료를 새 버전으로 복원한다", async () => {
  vi.mocked(api.scienceCatalog).mockResolvedValueOnce({
    revision: 0,
    version_id: null,
    term_count: 0,
    source: null,
    terms: [],
  });
  vi.mocked(api.scienceCatalogHistory).mockResolvedValue({
    items: [catalog],
    next_offset: null,
  });
  vi.mocked(api.scienceCatalogVersion).mockResolvedValue(catalog);
  vi.mocked(api.restoreScienceCatalog).mockResolvedValue({
    revision: 2,
    version_id: "v2",
    term_count: 1,
    operation: "RESTORE",
  });
  render(<ScienceTermsAdmin />);
  fireEvent.click(
    screen.getByRole("button", { name: "현재 용어 자료 불러오기" }),
  );
  await screen.findByText(/등록 자료 없음/);
  fireEvent.click(screen.getByRole("button", { name: "용어 버전 이력" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "v1 복원 미리보기" }),
  );
  await screen.findByRole("region", { name: "용어 버전 복원 미리보기" });
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "현재 용어 자료 불러오기" }),
    ).not.toBeDisabled(),
  );
  expect(
    screen.getByRole("button", { name: "이 용어 버전 복원" }),
  ).toBeDisabled();
  fireEvent.click(
    screen.getByLabelText(
      "출처·사용 권한을 확인했고 이 내용을 새 버전으로 복원합니다",
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "이 용어 버전 복원" }));
  await screen.findByText("용어 자료 v2 복원 완료");
  expect(api.restoreScienceCatalog).toHaveBeenCalledWith(
    expect.objectContaining({ expected_revision: 1, version_id: "v1" }),
  );
});
it("선택한 파일 형식이 틀리면 내용을 서버로 보내지 않는다", async () => {
  render(<ScienceTermsAdmin />);
  fireEvent.change(screen.getByLabelText("용어 CSV/JSON"), {
    target: { files: [new File(["private"], "bad.exe")] },
  });
  expect(await screen.findByRole("alert")).toHaveTextContent("CSV/JSON");
  expect(api.previewScienceCatalog).not.toHaveBeenCalled();
});
it("확인은 수동 실행이며 UTF-16 원표기 강조·원발화 이동·기존 구간 재생을 연결한다", async () => {
  const { container, onNavigate, onPlay } = panel();
  expect(api.matchScienceTerms).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "저장본의 과학 용어 확인" }),
  );
  await screen.findByText("수정본 2회 · 원문 0회");
  expect(
    [...container.querySelectorAll("mark")].map((m) => m.textContent),
  ).toEqual(["질량", "질량"]);
  expect(container.querySelector(".concordance")?.textContent).toBe(
    researchTranscript.segments[0].text,
  );
  expect(screen.getByRole("link", { name: "출처 보기" })).toHaveAttribute(
    "href",
    source.url,
  );
  fireEvent.click(screen.getByRole("button", { name: "용어 발화 보기" }));
  fireEvent.click(screen.getByRole("button", { name: "용어 구간 듣기" }));
  expect(onNavigate).toHaveBeenCalledWith("a");
  expect(onPlay).toHaveBeenCalledWith({ start_ms: 0, end_ms: 1000 });
});
it.each([
  "source_sha256",
  "structure_revision",
  "segment_revisions",
  "scope",
  "complete_counts",
])("출처 또는 저장 버전이 다른 결과는 거절한다: %s", async (field) => {
  const bad = {
    ...report,
    [field]:
      field === "segment_revisions"
        ? { a: 99 }
        : field === "complete_counts"
          ? false
          : "wrong",
  };
  vi.mocked(api.matchScienceTerms).mockResolvedValue(bad as ScienceMatches);
  panel();
  fireEvent.click(
    screen.getByRole("button", { name: "저장본의 과학 용어 확인" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "저장본이 바뀌었습니다",
  );
  expect(screen.queryByRole("button", { name: "용어 발화 보기" })).toBeNull();
});
it("미저장 상태가 되면 진행 요청을 취소하고 늦은 응답을 표시하지 않는다", async () => {
  let resolve!: (v: ScienceMatches) => void;
  vi.mocked(api.matchScienceTerms).mockImplementation(
    () =>
      new Promise((r) => {
        resolve = r;
      }),
  );
  const { rerender, onNavigate, onPlay } = panel();
  fireEvent.click(
    screen.getByRole("button", { name: "저장본의 과학 용어 확인" }),
  );
  const signal = vi.mocked(api.matchScienceTerms).mock.calls[0][2]!;
  rerender(
    <ScienceTermsPanel
      context={context}
      transcript={researchTranscript}
      disabled
      onNavigate={onNavigate}
      onPlay={onPlay}
    />,
  );
  expect(signal.aborted).toBe(true);
  await act(async () => resolve(report));
  expect(screen.queryByRole("button", { name: "용어 발화 보기" })).toBeNull();
  expect(
    screen.getByRole("button", { name: "저장본의 과학 용어 확인" }),
  ).toBeDisabled();
});
it("시간 미상은 듣기를 막고 원문에만 있는 표기를 오류로 확정하지 않는다", async () => {
  vi.mocked(api.matchScienceTerms).mockResolvedValue({
    ...report,
    items: [
      {
        ...report.items[0],
        segment_id: "c",
        saved_occurrences: 0,
        original_occurrences: 1,
        spans: [],
      },
    ],
  });
  panel();
  fireEvent.click(
    screen.getByRole("button", { name: "저장본의 과학 용어 확인" }),
  );
  await screen.findByText(/원문에만 있는 표기/);
  expect(screen.getByRole("button", { name: "용어 구간 듣기" })).toBeDisabled();
});
it("등록 자료가 없음을 표시하고 검색·다음 페이지는 필터만 전송한다", async () => {
  vi.mocked(api.matchScienceTerms).mockResolvedValueOnce({
    ...report,
    catalog: { revision: 0, version_id: null, term_count: 0, source: null },
    items: [],
    matched_terms: [],
    total: 0,
  });
  panel();
  fireEvent.click(
    screen.getByRole("button", { name: "저장본의 과학 용어 확인" }),
  );
  await screen.findByText(/등록된 용어 자료가 없습니다/);
  fireEvent.change(screen.getByLabelText("과학 용어·영역·교육과정 코드 검색"), {
    target: { value: "질량" },
  });
  vi.mocked(api.matchScienceTerms).mockResolvedValueOnce({
    ...report,
    query: "질량",
    next_offset: 20,
    total: 21,
  });
  fireEvent.click(
    screen.getByRole("button", { name: "저장본의 과학 용어 확인" }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "다음 용어 결과" }),
  );
  await waitFor(() => expect(api.matchScienceTerms).toHaveBeenCalledTimes(3));
  expect(vi.mocked(api.matchScienceTerms).mock.calls[2][1]).toEqual({
    query: "질량",
    offset: 20,
    limit: 20,
  });
});
