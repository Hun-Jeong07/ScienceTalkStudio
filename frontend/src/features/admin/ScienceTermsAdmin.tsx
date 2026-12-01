import { useEffect, useRef, useState } from "react";
import { api } from "../../services/api";
import type {
  CatalogSource,
  CatalogFile,
  CatalogPreviewResult,
  ScienceCatalog,
  CatalogMeta,
} from "../../types/science-terms";

const blankSource: CatalogSource = {
  title: "",
  url: "",
  version: "",
  usagePermission: "",
  rightsConfirmed: false,
};
const columns = [
  "term",
  "normalizedTerm",
  "subjectArea",
  "schoolLevel",
  "grade",
  "curriculumCode",
  "relatedTerms",
  "source",
  "version",
];
export default function ScienceTermsAdmin() {
  const [catalog, setCatalog] = useState<ScienceCatalog | null>(null);
  const [source, setSource] = useState<CatalogSource>(blankSource);
  const [file, setFile] = useState<{
    file_name: string;
    file_text: string;
  } | null>(null);
  const [preview, setPreview] = useState<CatalogPreviewResult | null>(null);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const [replace, setReplace] = useState(false),
    [rows, setRows] = useState(20);
  const [history, setHistory] = useState<CatalogMeta[]>([]),
    [next, setNext] = useState<number | null>(null);
  const [restore, setRestore] = useState<ScienceCatalog | null>(null),
    [confirmRestore, setConfirmRestore] = useState(false);
  const pending = useRef({ key: "", id: "" });
  const urls = useRef<string[]>([]);
  useEffect(
    () => () => urls.current.forEach((u) => URL.revokeObjectURL(u)),
    [],
  );
  function invalidate() {
    setPreview(null);
    setReplace(false);
    setNotice("");
  }
  function setField<K extends keyof CatalogSource>(
    key: K,
    value: CatalogSource[K],
  ) {
    invalidate();
    setSource((s) => ({ ...s, [key]: value }));
  }
  async function load() {
    const data = await api.scienceCatalog();
    setCatalog(data);
    return data;
  }
  async function action(work: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      setError(
        e instanceof Error ? e.message : "용어 자료 작업에 실패했습니다.",
      );
    } finally {
      setBusy(false);
    }
  }
  function requestId(key: string) {
    if (pending.current.key !== key)
      pending.current = { key, id: crypto.randomUUID() };
    return pending.current.id;
  }
  async function readFile(selected?: File) {
    invalidate();
    setFile(null);
    setSource((s) => ({ ...s, rightsConfirmed: false }));
    if (!selected) return;
    await action(async () => {
      if (!/\.(csv|json)$/i.test(selected.name) || selected.size > 524288)
        throw new Error("UTF-8 CSV/JSON을 512KiB 이하로 선택하세요.");
      const text = new TextDecoder("utf-8", { fatal: true }).decode(
        await selected.arrayBuffer(),
      );
      setFile({ file_name: selected.name, file_text: text });
      if (/\.json$/i.test(selected.name)) {
        try {
          const data = JSON.parse(text);
          if (data.source && typeof data.source === "object")
            setSource({
              ...blankSource,
              title: String(data.source.title || ""),
              url: String(data.source.url || ""),
              version: String(data.source.version || ""),
              usagePermission: String(data.source.usagePermission || ""),
            });
        } catch {
          /* Server reports malformed JSON without echoing the file. */
        }
      }
    });
  }
  function template() {
    const url = URL.createObjectURL(
      new Blob([`\uFEFF${columns.join(",")}\r\n`], {
        type: "text/csv;charset=utf-8",
      }),
    );
    urls.current.push(url);
    const link = document.createElement("a");
    link.href = url;
    link.download = "science-terms-template.csv";
    document.body.append(link);
    link.click();
    link.remove();
  }
  const payload: CatalogFile | null = file ? { ...file, source } : null;
  return (
    <details className="settings-card science-admin">
      <summary>과학 용어 자료 관리</summary>
      <p className="muted">
        사용 권한이 있는 자료만 등록합니다. 공식 교육과정 자료는 자동으로 채우지
        않습니다.
      </p>
      <div className="coverage-actions">
        <button
          type="button"
          className="button secondary"
          disabled={busy}
          onClick={() =>
            void action(async () => {
              await load();
            })
          }
        >
          현재 용어 자료 불러오기
        </button>
        <button
          type="button"
          className="button secondary"
          disabled={busy}
          onClick={template}
        >
          빈 CSV 서식
        </button>
      </div>
      {catalog && (
        <p>
          현재 v{catalog.revision} · {catalog.term_count}개
          {catalog.source
            ? ` · ${catalog.source.title} (${catalog.source.version})`
            : " · 등록 자료 없음"}
        </p>
      )}
      {catalog?.source && (
        <button
          type="button"
          className="button text-button"
          disabled={busy}
          onClick={() => {
            setSource({ ...catalog.source!, rightsConfirmed: false });
            invalidate();
          }}
        >
          현재 출처 정보 사용
        </button>
      )}
      <fieldset disabled={busy} className="term-options">
        <legend>파일과 출처</legend>
        <label className="field">
          용어 CSV/JSON
          <input
            type="file"
            accept=".csv,.json"
            onChange={(e) => void readFile(e.target.files?.[0])}
          />
        </label>
        <label className="field">
          자료명
          <input
            maxLength={200}
            value={source.title}
            onChange={(e) => setField("title", e.target.value)}
          />
        </label>
        <label className="field">
          출처 URL
          <input
            type="url"
            maxLength={2000}
            value={source.url}
            onChange={(e) => setField("url", e.target.value)}
          />
        </label>
        <label className="field">
          자료 버전
          <input
            maxLength={100}
            value={source.version}
            onChange={(e) => setField("version", e.target.value)}
          />
        </label>
        <label className="field">
          사용 권한 기록
          <textarea
            maxLength={1000}
            value={source.usagePermission}
            onChange={(e) => setField("usagePermission", e.target.value)}
          />
        </label>
        <label>
          <input
            type="checkbox"
            checked={source.rightsConfirmed}
            onChange={(e) => setField("rightsConfirmed", e.target.checked)}
          />{" "}
          자료 사용 권한을 확인했습니다
        </label>
        <button
          type="button"
          className="button secondary"
          disabled={
            !payload ||
            !source.rightsConfirmed ||
            !source.title.trim() ||
            !source.version.trim() ||
            !source.usagePermission.trim()
          }
          onClick={() =>
            void action(async () => {
              if (!payload) return;
              const data = await api.previewScienceCatalog(payload);
              setPreview(data);
              setRows(20);
              setReplace(false);
              setNotice("");
            })
          }
        >
          용어 자료 미리보기
        </button>
      </fieldset>
      {preview && (
        <section aria-label="용어 자료 미리보기" className="structure-preview">
          <p>
            {preview.term_count}개 · 추가 {preview.added} · 변경{" "}
            {preview.changed} · 현재 목록에서 제외 {preview.removed}
          </p>
          <p>
            {preview.source.title} · {preview.source.version} · 기준 v
            {preview.expected_revision}
          </p>
          <ul>
            {preview.terms.slice(0, rows).map((t) => (
              <li key={t.term}>
                <strong>{t.term}</strong> · {t.subjectArea} · {t.schoolLevel}{" "}
                {t.grade} · {t.curriculumCode}{" "}
                {t.normalizedTerm ? `· 대표 표기 ${t.normalizedTerm}` : ""}
              </li>
            ))}
          </ul>
          {rows < preview.terms.length && (
            <button
              type="button"
              className="button secondary"
              onClick={() => setRows((n) => n + 20)}
            >
              용어 미리보기 더 보기
            </button>
          )}
          {preview.expected_revision > 0 && (
            <label>
              <input
                type="checkbox"
                disabled={busy}
                checked={replace}
                onChange={(e) => setReplace(e.target.checked)}
              />{" "}
              이 자료로 현재 목록을 바꿉니다. 이전 버전은 보존됩니다.
            </label>
          )}
          <button
            type="button"
            className="button primary"
            disabled={busy || (preview.expected_revision > 0 && !replace)}
            onClick={() =>
              void action(async () => {
                if (!payload) return;
                const data = {
                  ...payload,
                  expected_revision: preview.expected_revision,
                  preview_sha256: preview.preview_sha256,
                  preview_token: preview.preview_token,
                };
                const receipt = await api.importScienceCatalog({
                  ...data,
                  request_id: requestId(JSON.stringify(data)),
                });
                setNotice(
                  `용어 자료 v${receipt.revision} 저장 완료 · ${receipt.term_count}개`,
                );
                setPreview(null);
                pending.current = { key: "", id: "" };
                await load();
              })
            }
          >
            용어 자료 저장
          </button>
        </section>
      )}
      {catalog && (
        <div className="coverage-actions">
          {(["csv", "json"] as const).map((format) => (
            <button
              key={format}
              type="button"
              className="button secondary"
              disabled={busy}
              onClick={() =>
                void action(async () => {
                  const receipt = await api.downloadScienceCatalog(format);
                  if (receipt) urls.current.push(receipt.url);
                })
              }
            >
              용어 {format.toUpperCase()}
            </button>
          ))}
          <button
            type="button"
            className="button secondary"
            disabled={busy}
            onClick={() =>
              void action(async () => {
                const data = await api.scienceCatalogHistory();
                setHistory(data.items);
                setNext(data.next_offset);
              })
            }
          >
            용어 버전 이력
          </button>
        </div>
      )}
      {history.length > 0 && (
        <ul>
          {history.map((v) => (
            <li key={v.version_id}>
              v{v.revision} · {v.term_count}개 · {v.source?.title}{" "}
              <button
                type="button"
                className="button text-button"
                disabled={busy}
                onClick={() =>
                  void action(async () => {
                    if (v.version_id) {
                      setRestore(await api.scienceCatalogVersion(v.version_id));
                      setConfirmRestore(false);
                      await load();
                    }
                  })
                }
              >
                v{v.revision} 복원 미리보기
              </button>
            </li>
          ))}
        </ul>
      )}
      {next !== null && (
        <button
          type="button"
          className="button secondary"
          disabled={busy}
          onClick={() =>
            void action(async () => {
              const data = await api.scienceCatalogHistory(next);
              setHistory((h) => [...h, ...data.items]);
              setNext(data.next_offset);
            })
          }
        >
          용어 이력 더 보기
        </button>
      )}
      {restore && (
        <section
          aria-label="용어 버전 복원 미리보기"
          className="structure-preview"
        >
          <p>
            v{restore.revision} · {restore.term_count}개 ·{" "}
            {restore.source?.title} ({restore.source?.version})
          </p>
          <ul>
            {restore.terms.map((t) => (
              <li key={t.term}>
                {t.term} · {t.curriculumCode}
              </li>
            ))}
          </ul>
          <label>
            <input
              type="checkbox"
              checked={confirmRestore}
              disabled={busy}
              onChange={(e) => setConfirmRestore(e.target.checked)}
            />{" "}
            출처·사용 권한을 확인했고 이 내용을 새 버전으로 복원합니다
          </label>
          <button
            type="button"
            className="button secondary"
            disabled={
              busy || !confirmRestore || !catalog || !restore.version_id
            }
            onClick={() =>
              void action(async () => {
                if (!catalog || !restore.version_id) return;
                const data = {
                  expected_revision: catalog.revision,
                  version_id: restore.version_id,
                };
                const receipt = await api.restoreScienceCatalog({
                  ...data,
                  request_id: requestId(JSON.stringify(data)),
                });
                setNotice(`용어 자료 v${receipt.revision} 복원 완료`);
                setRestore(null);
                pending.current = { key: "", id: "" };
                await load();
              })
            }
          >
            이 용어 버전 복원
          </button>
        </section>
      )}
      {notice && <p role="status">{notice}</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <details>
        <summary>입력 형식</summary>
        <p>
          CSV는 term 열이 필수입니다. 선택 열: {columns.slice(1).join(", ")}.
          relatedTerms는 세미콜론 구분 또는 JSON 배열입니다. JSON은 terms 배열
          또는 내보낸 JSON을 사용합니다. 최대 500개·512KiB, 저장 자료
          400KiB입니다. 파일에 출처가 있으면 입력한 출처와 같아야 합니다.
        </p>
      </details>
    </details>
  );
}
