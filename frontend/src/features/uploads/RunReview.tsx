import { useEffect, useState } from "react";
import CoreTranscriptEditor from "../../components/CoreTranscriptEditor";
import TranscriptEditor from "../../components/TranscriptEditor";
import ComparisonPanel from "../../components/ComparisonPanel";
import SnapshotPanel from "../../components/SnapshotPanel";
import StudyTimingPanel from "../../components/StudyTimingPanel";
import ResearchEvaluationPanel from "../../components/ResearchEvaluationPanel";
import ValidationPipelinePanel from "../../components/ValidationPipelinePanel";
import ClovaImportPanel from "./ClovaImportPanel";
import { api } from "../../services/api";
import type { ReviewContext, Transcript } from "../../types";

export default function RunReview({
  context,
  uid,
  authMode,
  onClose,
}: {
  context: ReviewContext;
  uid: string;
  authMode: string;
  onClose: () => void;
}) {
  const [transcript, setTranscript] = useState<Transcript | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const core = import.meta.env.VITE_AUTH_MODE === "firebase";
  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError("");
    setTranscript(null);
    void api
      .runTranscript(context)
      .then((data) => {
        if (alive) setTranscript(data);
      })
      .catch((e) => {
        if (alive) setError(e.message);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [context.project_id, context.job_id, context.run_id]);
  return (
    <>
      <ClovaImportPanel
        context={context}
        onImported={async () => {
          const next = await api.runTranscript(context);
          setTranscript(next);
          setError("");
        }}
      />
      {!core && <ResearchEvaluationPanel context={context} />}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {loading && <p role="status">전사 불러오는 중…</p>}
      {transcript ? (
        core ? (
          <>
            <CoreTranscriptEditor
              transcript={transcript}
              setTranscript={setTranscript}
              context={context}
              onClose={onClose}
            />
            <ValidationPipelinePanel context={context} transcript={transcript} />
          </>
        ) : (
          <>
            <ComparisonPanel key={`comparison-${context.run_id}`} context={context} />
            <TranscriptEditor
              transcript={transcript}
              setTranscript={setTranscript}
              context={context}
              draftScope={`${authMode}-${uid}-${context.project_id}-${context.job_id}-${context.run_id}`}
              onClose={onClose}
              onReload={async () => {
                const next = await api.runTranscript(context);
                setTranscript(next);
                setError("");
              }}
            />
          </>
        )
      ) : (
        !loading && (
          <>
            {!core && <ValidationPipelinePanel context={context} />}
            {!core && <StudyTimingPanel key={`timing-${context.run_id}`} context={context} />}
            {!core && <SnapshotPanel key={`snapshots-${context.run_id}`} context={context} />}
            <button className="button secondary" onClick={onClose}>음성·작업으로</button>
          </>
        )
      )}
    </>
  );
}
