import type { RetentionPreview } from "../types/retention";
import { retentionLabels } from "../types/retention";
export default function RetentionImpact({
  preview,
}: {
  preview: RetentionPreview;
}) {
  return (
    <div className="retention-impact" aria-label="자료 영향 미리보기">
      <p>이 서버와 프로젝트 메타데이터 기준 · 실제 삭제 없음</p>
      <ul>
        {preview.categories.map((kind) => {
          const item = preview.artifacts[kind];
          return (
            <li key={kind}>
              <strong>{retentionLabels[kind]}</strong> · 파일 {item.local_files}
              개 ({item.local_bytes.toLocaleString()} bytes) · 기록{" "}
              {item.metadata_records}개
              <small>
                {" "}
                ·{" "}
                {item.retention_days === null
                  ? "기간 미설정"
                  : `${item.retention_days}일 · ${item.due_at ? `${new Date(item.due_at).toLocaleString("ko-KR")}${item.due ? " (기한 도달)" : ""}` : "기준 시각 미상"}`}
              </small>
            </li>
          );
        })}
      </ul>
      {preview.hold.active && (
        <p role="status">보존 보호 중 · {preview.hold.reason}</p>
      )}
      {preview.active_work && <p role="status">진행 중인 작업이 있습니다.</p>}
      {!preview.complete && (
        <p role="status">
          목록 한도 또는 자료 상태로 일부만 확인했습니다. 승인할 수 없습니다.
        </p>
      )}
      {preview.categories.includes("asr_original") && (
        <p>
          ASR 원본은 현재 편집기의 기반 자료입니다. 독립 보존 처리가 필요합니다.
        </p>
      )}
      <p className="muted">
        외부 제공자의 보관 사본은 확인하지 못했습니다. 승인과 실제 삭제 완료는
        다릅니다.
      </p>
    </div>
  );
}
