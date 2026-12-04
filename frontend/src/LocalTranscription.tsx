import { useEffect, useRef, useState } from "react";
import "./local-transcription.css";

type Segment = { id: string; start_ms: number; end_ms: number; text: string };
type Item = { id: string; file_name: string; status: string; processed_seconds: number;
  duration_seconds: number; segment_count: number; elapsed_seconds: number; error: string | null };
type Detail = Item & { revision: number | null; segments: Segment[]; edits: Array<{segment_id:string;before:string;after:string}> };
const names: Record<string,string> = { QUEUED:"시작 대기", LOADING_MODEL:"모델 불러오는 중", TRANSCRIBING:"PC에서 전사 중",
  COMPLETED:"전사 완료", CANCELLED:"중단됨", FAILED:"전사 실패" };
const token = () => document.querySelector<HTMLMetaElement>('meta[name="local-asr-token"]')?.content || "";
async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  if (!path.startsWith("/api/local/")) throw new Error("로컬 주소만 사용할 수 있습니다.");
  const headers = new Headers(init.headers); headers.set("X-Local-Token", token());
  const response = await fetch(path, { ...init, headers, credentials:"omit" });
  if (!response.ok) { const error = await response.json().catch(() => ({})); throw new Error(error.detail || "요청을 처리하지 못했습니다."); }
  return response.json() as Promise<T>;
}
function clock(seconds: number) { const value = Math.max(0, Math.floor(seconds)); return `${Math.floor(value/60)}:${String(value%60).padStart(2,"0")}`; }

export default function LocalTranscription() {
  const [items,setItems] = useState<Item[]>([]), [active,setActive] = useState<string|null>(new URLSearchParams(location.search).get("job"));
  const [job,setJob] = useState<Detail|null>(null), [file,setFile] = useState<File|null>(null);
  const [error,setError] = useState(""), [busy,setBusy] = useState(false), [ready,setReady] = useState(false);
  const [changes,setChanges] = useState<Record<string,string>>({}), [audioUrl,setAudioUrl] = useState("");
  const audio = useRef<HTMLAudioElement>(null), stopAt = useRef<number|null>(null);
  const dirty = Object.keys(changes).length > 0;
  useEffect(() => {
    let closed = false;
    async function refresh() {
      try {
        const value = await request<{items:Item[];model_ready:boolean}>("/api/local/jobs");
        if (closed) return; setItems(value.items); setReady(value.model_ready);
        if (active) {
          const detail = await request<Detail>(`/api/local/jobs/${active}`);
          // Retain the editing revision so another tab causes a save conflict.
          if (!closed) setJob(current => current?.id === detail.id && current.status === "COMPLETED" ? current : detail);
        }
      } catch (e) { if (!closed) setError(e instanceof Error ? e.message : "연결을 확인하세요."); }
    }
    let timer: ReturnType<typeof setTimeout>;
    async function poll() { await refresh(); if (!closed) timer = setTimeout(() => void poll(),2500); }
    void poll();
    return () => { closed = true; clearTimeout(timer); };
  }, [active]);
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController(); let objectUrl = "";
    setAudioUrl("");
    void fetch(`/api/local/jobs/${active}/audio`, { headers:{"X-Local-Token":token()}, signal:controller.signal, credentials:"omit" })
      .then(async response => { if (!response.ok) throw new Error(); return response.blob(); })
      .then(blob => { if (!controller.signal.aborted) { objectUrl = URL.createObjectURL(blob); setAudioUrl(objectUrl); } })
      .catch(() => { if (!controller.signal.aborted) setError("이 PC에서 음성을 불러오지 못했습니다."); });
    return () => { controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [active]);
  function choose(id:string) { if (busy) return; if (dirty) { setError("수정 내용을 먼저 저장하세요."); return; } setActive(id); setJob(null); setChanges({}); setError(""); }
  async function start() {
    if (!file) return;
    setBusy(true);setError("");
    try {
      const value = await request<Item>("/api/local/jobs", {method:"POST",headers:{"Content-Type":"application/octet-stream","X-File-Name":encodeURIComponent(file.name)},body:file});
      setChanges({});setActive(value.id);setJob(null);
    } catch(e) {setError(e instanceof Error ? e.message : "전사를 시작하지 못했습니다.");}
    finally {setBusy(false);}
  }
  async function save() {
    if (!job || job.revision === null) return;
    setBusy(true);setError("");
    try {
      const texts = Object.fromEntries(job.segments.map(s => [s.id,changes[s.id] ?? s.text]));
      const result = await request<Detail>(`/api/local/jobs/${job.id}`, {method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify({revision:job.revision,changes:texts})});
      setJob(result);setChanges({});
    } catch(e) {setError(e instanceof Error ? e.message : "저장하지 못했습니다.");}
    finally {setBusy(false);}
  }
  async function download(format:string) {
    if (!job || dirty) return;
    try {
      const response = await fetch(`/api/local/jobs/${job.id}/export?format=${format}`, {headers:{"X-Local-Token":token()},credentials:"omit"});
      if (!response.ok) throw new Error("내보내지 못했습니다.");
      const url = URL.createObjectURL(await response.blob()), link = document.createElement("a");
      link.href=url;link.download=`sciencetalk-local.${format}`;link.click();setTimeout(() => URL.revokeObjectURL(url),1000);
    } catch(e) {setError(e instanceof Error ? e.message : "내보내지 못했습니다.");}
  }
  function listen(segment:Segment) { if (audio.current) {audio.current.currentTime=segment.start_ms/1000;stopAt.current=segment.end_ms/1000;void audio.current.play().catch(() => setError("재생 버튼을 다시 눌러주세요."));} }
  return <div className="pc-app">
    <header className="pc-header"><div><h1>ScienceTalk Studio</h1><p>PC 전사·검토</p></div><strong className="pc-badge">이 PC에서만 처리</strong></header>
    <p className="pc-note">음성과 전사문은 외부 서버로 보내지 않습니다. 파일과 수정본은 이 PC에 저장됩니다.</p>
    {error && <p role="alert" className="pc-error">{error}</p>}
    <section className="pc-card"><h2>음성 파일</h2>
      <input aria-label="전사할 MP3 또는 WAV" type="file" accept=".mp3,.wav" disabled={busy} onChange={event => setFile(event.target.files?.[0] || null)} />
      <button onClick={() => void start()} disabled={!file || !ready || busy || dirty}>{busy ? "처리 중…" : "로컬 전사 시작"}</button>
      <p className="pc-muted">MP3·WAV · 최대 100MB·2시간 {ready ? "· 모델 준비됨" : "· 로컬 모델을 먼저 준비하세요"}</p>
    </section>
    <div className="pc-layout"><aside className="pc-card"><h2>저장된 작업</h2>
      {items.length === 0 && <p className="pc-muted">아직 시작한 작업이 없습니다.</p>}
      {items.map(item => <button key={item.id} className={active===item.id ? "pc-job pc-selected" : "pc-job"} onClick={() => choose(item.id)}><span>{item.file_name}</span><small>{names[item.status] || item.status}</small></button>)}
    </aside><main className="pc-card">
      {!job ? <p>파일을 올려 전사를 시작하거나 저장된 작업을 선택하세요.</p> : <>
        <h2>{job.file_name}</h2><p aria-live="polite">{names[job.status] || job.status} · {clock(job.processed_seconds)} / {clock(job.duration_seconds)} · {job.segment_count}개 발화</p>
        <progress aria-label="전사 진행률" value={job.processed_seconds} max={job.duration_seconds || 1} />
        {job.status === "FAILED" && <p role="alert">로컬 인식을 완료하지 못했습니다. 원본은 보존했습니다. ({job.error})</p>}
        {["QUEUED","LOADING_MODEL","TRANSCRIBING"].includes(job.status) && <button onClick={() => {void request(`/api/local/jobs/${job.id}/cancel`,{method:"POST"}).then(() => setError("중단 요청을 보냈습니다. 현재 구간 처리 후 멈춥니다.")).catch(() => setError("중단 요청을 확인하지 못했습니다."));}}>전사 중단</button>}
        <audio ref={audio} controls src={audioUrl || undefined} onTimeUpdate={() => {if (audio.current && stopAt.current!==null && audio.current.currentTime>=stopAt.current) {audio.current.pause();stopAt.current=null;}}} />
        <div className="pc-actions"><button onClick={() => {stopAt.current=null;void audio.current?.play().catch(() => setError("재생 버튼을 다시 눌러주세요."));}} disabled={!audioUrl}>전체 듣기</button>
          <button onClick={() => void save()} disabled={!dirty || busy || job.status!=="COMPLETED"}>수정 저장</button>
          {['txt','json','srt'].map(format => <button key={format} disabled={dirty || !job.segments.length} onClick={() => void download(format)}>{format.toUpperCase()}</button>)}</div>
        {dirty && <p className="pc-muted">수정 내용을 저장한 뒤 내보내세요.</p>}
        {job.status!=="COMPLETED" && <p className="pc-muted">진행 중인 결과입니다. 완료 후 수정할 수 있습니다.</p>}
        <div>{job.segments.map((segment,index) => <div className="pc-segment" key={segment.id}>
          <button aria-label={`${index+1}번 발화 듣기`} onClick={() => listen(segment)} disabled={!audioUrl}>▶ {clock(segment.start_ms/1000)}</button>
          <textarea aria-label={`${index+1}번 발화 수정`} value={changes[segment.id] ?? segment.text} readOnly={job.status!=="COMPLETED"} onChange={event => setChanges(previous => ({...previous,[segment.id]:event.target.value}))} />
        </div>)}</div>
        <details><summary>수정 이력 {job.edits.length}개</summary>{job.edits.map((edit,index) => <p key={index}>{edit.before} → {edit.after}</p>)}</details>
      </>}
    </main></div>
  </div>;
}
