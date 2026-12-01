import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import OperationsPanel from "../features/admin/OperationsPanel";
import CloudflareEstimate from "../features/uploads/CloudflareEstimate";
import { api } from "../services/api";
import {
  creationMonth,
  operationsSummary,
} from "../services/operations-summary";
import {
  metadataPage,
  policySnapshot,
  usageDashboard,
  usageEstimate,
  usageJob,
  usageMonth,
  usageRun,
} from "./operations-fixture";
import type { AudioJob } from "../types";
import type { MetadataPage } from "../types/operations";

vi.mock("../services/api", () => ({
  api: {
    operations: vi.fn(),
    operationsPage: vi.fn(),
    usagePolicy: vi.fn(),
    saveUsagePolicy: vi.fn(),
    usagePolicyHistory: vi.fn(),
    cloudflareEstimate: vi.fn(),
  },
}));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.operations).mockResolvedValue(structuredClone(usageDashboard));
  vi.mocked(api.operationsPage).mockImplementation(async (kind) =>
    metadataPage(kind),
  );
  vi.mocked(api.usagePolicy).mockResolvedValue(structuredClone(policySnapshot));
  vi.mocked(api.saveUsagePolicy).mockResolvedValue({
    revision: 1,
    request_id: "test-id",
    created_at: usageDashboard.observed_at,
  });
  vi.mocked(api.cloudflareEstimate).mockResolvedValue(usageEstimate);
});
const collect = async () => {
  fireEvent.click(screen.getByRole("button", { name: "사용량·작업 불러오기" }));
  await screen.findByText(/모든 페이지 조회/);
};

it("집계는 생성일을 UTC로 비교하고 모의 호출·미상 길이를 실제 값에 섞지 않는다", () => {
  expect(creationMonth("2026-12-01T00:30:00+09:00")).toBe("2026-11");
  expect(creationMonth("invalid")).toBeNull();
  const summary = operationsSummary(
    [
      usageJob,
      {
        ...usageJob,
        job_id: "unknown",
        duration_seconds: null,
        size_bytes: null,
      },
      { ...usageJob, job_id: "date", created_at: null },
    ],
    [
      usageRun,
      { ...usageRun, run_id: "mock", mode: "mock", external_asr_calls: 99 },
      { ...usageRun, run_id: "missing", external_asr_calls: null },
    ],
    usageMonth,
  );
  expect(summary.owners[0]).toMatchObject({
    jobs: 2,
    live_runs: 2,
    mock_runs: 1,
    calls: 2,
    unknown_calls: 1,
    seconds: 120,
    bytes: 1048576,
    unknown_duration: 1,
  });
  expect(summary.unknown_creation_date).toBe(1);
  expect(summary.unknown_sizes).toBe(1);
});
it("버튼 전에는 요청하지 않고 전체 페이지 집계와 미확인 청구·한도를 구분한다", async () => {
  render(<OperationsPanel />);
  expect(api.operations).not.toHaveBeenCalled();
  expect(api.operationsPage).not.toHaveBeenCalled();
  expect(api.usagePolicy).not.toHaveBeenCalled();
  await collect();
  expect(
    screen.getByText(/목표 500원.*실제 청구액.*미확인/),
  ).toBeInTheDocument();
  const table = screen.getByRole("table");
  expect(within(table).getByText("1 / 0")).toBeInTheDocument();
  expect(within(table).getByText("2.00")).toBeInTheDocument();
  expect(screen.getByText(/RESULT_UNCONFIRMED/)).toBeInTheDocument();
  expect(
    screen.getByRole("link", { name: "Cloudflare 기준", hidden: true }),
  ).toHaveAttribute("href", usageDashboard.reference.cloudflare.source);
  fireEvent.change(screen.getByLabelText("실행 표시"), {
    target: { value: "active" },
  });
  expect(screen.queryByText(/RESULT_UNCONFIRMED/)).toBeNull();
});
it("다음 커서로 전 범위를 읽고 같은 메타데이터를 두 번 세지 않는다", async () => {
  vi.mocked(api.operationsPage).mockImplementation(async (kind, cursor) =>
    kind === "jobs" && !cursor
      ? metadataPage(kind, [usageJob], "page2")
      : metadataPage(kind),
  );
  render(<OperationsPanel />);
  await collect();
  expect(api.operationsPage).toHaveBeenCalledTimes(3);
  expect(vi.mocked(api.operationsPage).mock.calls[2].slice(0, 2)).toEqual([
    "jobs",
    "page2",
  ]);
  expect(screen.getByRole("status")).toHaveTextContent("업로드 1개 / 실행 1개");
});
it("중간 실패는 이전 페이지를 남기고 수동 계속 집계로 복구한다", async () => {
  let failed = false;
  vi.mocked(api.operationsPage).mockImplementation(async (kind, cursor) => {
    if (kind === "jobs" && !cursor)
      return metadataPage(kind, [usageJob], "page2");
    if (cursor && !failed) {
      failed = true;
      throw new Error("요청 제한 · 잠시 후 다시 시도");
    }
    return kind === "runs" ? metadataPage(kind) : metadataPage(kind, []);
  });
  render(<OperationsPanel />);
  fireEvent.click(screen.getByRole("button", { name: "사용량·작업 불러오기" }));
  await screen.findByRole("alert");
  expect(screen.getByRole("status")).toHaveTextContent("일부 페이지 조회");
  const calls = vi.mocked(api.operationsPage).mock.calls.length;
  await act(async () => Promise.resolve());
  expect(api.operationsPage).toHaveBeenCalledTimes(calls);
  fireEvent.click(
    screen.getByRole("button", { name: "남은 페이지 계속 집계" }),
  );
  await screen.findByText(/모든 페이지 조회/);
  expect(screen.getByRole("status")).toHaveTextContent("업로드 1개 / 실행 1개");
});
it("진행 요청을 중단하면 늦은 결과를 집계하지 않는다", async () => {
  const resolves: ((value: MetadataPage) => void)[] = [];
  vi.mocked(api.operationsPage).mockImplementation(
    () =>
      new Promise((r) => {
        resolves.push(r);
      }),
  );
  render(<OperationsPanel />);
  fireEvent.click(screen.getByRole("button", { name: "사용량·작업 불러오기" }));
  await waitFor(() => expect(api.operationsPage).toHaveBeenCalledTimes(2));
  const signal = vi.mocked(api.operationsPage).mock.calls[0][2]!;
  fireEvent.click(screen.getByRole("button", { name: "사용량 조회 중단" }));
  expect(signal.aborted).toBe(true);
  await act(async () =>
    resolves.forEach((resolve, i) =>
      resolve(metadataPage(i === 0 ? "jobs" : "runs")),
    ),
  );
  expect(screen.queryByText(/모든 페이지 조회/)).toBeNull();
});
it("반복 커서와 다른 조회 월을 거부한다", async () => {
  vi.mocked(api.operationsPage).mockImplementation(async (kind) =>
    metadataPage(kind, [], "same"),
  );
  const view = render(<OperationsPanel />);
  fireEvent.click(screen.getByRole("button", { name: "사용량·작업 불러오기" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("조회 페이지");
  view.unmount();
  vi.mocked(api.operations).mockResolvedValue({
    ...usageDashboard,
    month: "2000-01",
  });
  render(<OperationsPanel />);
  fireEvent.click(screen.getByRole("button", { name: "사용량·작업 불러오기" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("조회 월");
});
it("정책은 명시적으로 불러오고 숫자·이유가 맞을 때만 저장하며 재시도 ID를 보존한다", async () => {
  vi.mocked(api.saveUsagePolicy).mockRejectedValueOnce(
    new Error("응답 연결 끊김"),
  );
  render(<OperationsPanel />);
  fireEvent.click(screen.getByRole("button", { name: "현재 한도 불러오기" }));
  const save = await screen.findByRole("button", { name: "운영 한도 저장" });
  expect(save).toBeDisabled();
  fireEvent.change(screen.getByLabelText("계정 일일 전송 한도 (회)"), {
    target: { value: "241" },
  });
  fireEvent.change(screen.getByLabelText("변경 이유"), {
    target: { value: "합성 테스트" },
  });
  expect(save).toBeDisabled();
  fireEvent.change(screen.getByLabelText("계정 일일 전송 한도 (회)"), {
    target: { value: "20" },
  });
  fireEvent.click(screen.getByLabelText("Cloudflare 새 전송 일시 중지"));
  fireEvent.click(save);
  await screen.findByRole("alert");
  fireEvent.click(save);
  await screen.findByText("운영 한도 v1 저장 완료");
  const calls = vi.mocked(api.saveUsagePolicy).mock.calls;
  expect(calls).toHaveLength(2);
  expect(calls[0][0]).toEqual(calls[1][0]);
  expect(calls[0][0]).toMatchObject({
    expected_revision: 0,
    policy: { daily_calls: 20, cloudflare_paused: true },
  });
});
it("정책 충돌을 표시하고 감사 이력을 페이지별로 읽는다", async () => {
  vi.mocked(api.saveUsagePolicy).mockRejectedValue(
    new Error("최신 설정을 불러오세요"),
  );
  const event = {
    request_id: "id1",
    revision: 1,
    parent_revision: 0,
    policy: policySnapshot.policy,
    reason: "합성 한도",
    actor_uid: "admin",
    created_at: usageDashboard.observed_at,
  };
  vi.mocked(api.usagePolicyHistory)
    .mockResolvedValueOnce({ items: [event], next_offset: 1 })
    .mockResolvedValueOnce({
      items: [{ ...event, request_id: "id2", revision: 0 }],
      next_offset: null,
    });
  render(<OperationsPanel />);
  fireEvent.click(screen.getByRole("button", { name: "현재 한도 불러오기" }));
  await screen.findByRole("button", { name: "운영 한도 저장" });
  fireEvent.change(screen.getByLabelText("변경 이유"), {
    target: { value: "수정" },
  });
  fireEvent.click(screen.getByRole("button", { name: "운영 한도 저장" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("최신 설정");
  fireEvent.click(screen.getByRole("button", { name: "운영 한도 변경 이력" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "설정 이력 더 보기" }),
  );
  await waitFor(() =>
    expect(api.usagePolicyHistory).toHaveBeenLastCalledWith(1),
  );
});
it("예상량은 음성을 보내거나 전사를 접수하지 않고 수동으로 읽는다", async () => {
  render(
    <CloudflareEstimate
      job={{ id: "j", project_id: "p" } as AudioJob}
      disabled={false}
    />,
  );
  expect(api.cloudflareEstimate).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "예상량 확인" }));
  await screen.findByText(/2조각.*31초.*24.10 Neurons/);
  expect(
    screen.getByText(/조회 당시 로컬 한도: 접수 가능.*실제 순청구액 미확인/),
  ).toBeInTheDocument();
});
it("예상량 실패·한도 차단을 표시하고 현재 진행 중에는 조회를 막는다", async () => {
  vi.mocked(api.cloudflareEstimate).mockRejectedValueOnce(
    new Error("원장 확인 실패"),
  );
  const props = {
    job: { id: "j", project_id: "p" } as AudioJob,
    disabled: false,
  };
  const view = render(<CloudflareEstimate {...props} />);
  fireEvent.click(screen.getByRole("button", { name: "예상량 확인" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("원장 확인 실패");
  vi.mocked(api.cloudflareEstimate).mockResolvedValue({
    ...usageEstimate,
    allowed_by_local_limits: false,
    reason: "LOCAL_MONTHLY_LIMIT",
  });
  fireEvent.click(screen.getByRole("button", { name: "예상량 확인" }));
  await screen.findByText(/차단 \(LOCAL_MONTHLY_LIMIT\)/);
  view.rerender(<CloudflareEstimate {...props} disabled />);
  expect(screen.getByRole("button", { name: "예상량 확인" })).toBeDisabled();
});

it("큰 목록은 한 번의 조회 묶음을 제한하고 커서를 보존해 계속할 수 있다", async () => {
  vi.mocked(api.operationsPage).mockImplementation(async (kind, cursor) =>
    metadataPage(kind, [], `${kind}-${Number(cursor.split("-")[1] || 0) + 1}`),
  );
  render(<OperationsPanel />);
  fireEvent.click(screen.getByRole("button", { name: "사용량·작업 불러오기" }));
  const next = await screen.findByRole("button", {
    name: "남은 페이지 계속 집계",
  });
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "사용량·작업 불러오기" }),
    ).not.toBeDisabled(),
  );
  expect(api.operationsPage).toHaveBeenCalledTimes(40);
  vi.mocked(api.operationsPage).mockImplementation(async (kind) =>
    metadataPage(kind, []),
  );
  fireEvent.click(next);
  await screen.findByText(/모든 페이지 조회/);
  expect(vi.mocked(api.operationsPage).mock.calls[40][1]).toBe("jobs-20");
});

it("사용량 JSON은 조회 범위·미확인 청구액·관측 구간을 보존한다", async () => {
  let archive!: Blob;
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL = vi.fn((blob: Blob) => {
        archive = blob;
        return "blob:operations";
      });
      static revokeObjectURL = vi.fn();
    },
  );
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  render(<OperationsPanel />);
  await collect();
  fireEvent.click(screen.getByRole("button", { name: "사용량 JSON" }));
  const text = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = reject;
    reader.readAsText(archive);
  });
  const data = JSON.parse(text);
  expect(data).toMatchObject({
    month: usageMonth,
    timezone: "UTC",
    pagination_exhausted: true,
    atomic_snapshot: false,
    dashboard: { provider_bill_krw: null },
  });
  expect(data.started_at).toBeTruthy();
  expect(data.ended_at).toBeTruthy();
  expect(data.jobs).toHaveLength(1);
  expect(data.runs).toHaveLength(1);
});
