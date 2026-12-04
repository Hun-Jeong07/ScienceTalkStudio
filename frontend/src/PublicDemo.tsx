import {useEffect,useRef,useState} from 'react';
import {AudioLines,Check,Download,FileText,ShieldCheck} from 'lucide-react';
import {demoExport,loadDemo,publicGuideAudio,publicSamples,saveDemo,type DemoRow} from './services/public-demo';
import './public-demo.css';

const clock=(s:number) => `00:${String(Math.floor(s)).padStart(2,'0')}`;
export default function PublicDemo(){
  const [state,setState]=useState(loadDemo),[index,setIndex]=useState(0);
  const [draft,setDraft]=useState<DemoRow>(state.rows[0]);
  const [message,setMessage]=useState(''),[audioUrl,setAudioUrl]=useState('');
  const [position,setPosition]=useState(0),[repeat,setRepeat]=useState(false);
  const audio=useRef<HTMLAudioElement>(null);
  const current=state.rows[index],original=publicSamples[index];
  const dirty=draft.text!==current.text || draft.speaker!==current.speaker || draft.reviewed!==current.reviewed;
  useEffect(() => {const url=URL.createObjectURL(new Blob([publicGuideAudio()],{type:'audio/wav'}));setAudioUrl(url);return () => URL.revokeObjectURL(url);},[]);
  function play(at:number){if(audio.current){audio.current.currentTime=at;void audio.current.play().catch(() => setMessage('재생 버튼을 다시 눌러주세요.'));}}
  function choose(i:number){if(dirty){setMessage('수정 내용을 먼저 저장하세요.');return;}setIndex(i);setDraft(state.rows[i]);setMessage('');if(repeat)play(i*6);}
  function save(){try{const next=saveDemo(state,index,draft);setState(next);setDraft(next.rows[index]);setMessage('이 브라우저에 저장했습니다.');}catch(e){setMessage(e instanceof Error?e.message:'저장하지 못했습니다.');}}
  function download(format:'txt'|'csv'|'json'){
    if(dirty){setMessage('수정 내용을 먼저 저장하세요.');return;}
    const url=URL.createObjectURL(new Blob([demoExport(state,format)],{type:format==='json'?'application/json':'text/plain;charset=utf-8'}));
    const link=document.createElement('a');link.href=url;link.download=`sciencetalk-public-demo.${format}`;link.click();setTimeout(() => URL.revokeObjectURL(url),1000);
  }
  const reviewed=state.rows.filter(r => r.reviewed).length;
  return <div className="pub-app">
    <header className="pub-header"><a className="pub-brand" href="/"><span><AudioLines size={25}/></span><strong>ScienceTalk Studio</strong></a><span className="pub-pill">공개 체험</span></header>
    <main>
      <div className="pub-intro"><span className="pub-eyebrow">과학 교실 담화 전사·검토</span><h1>수업 속 대화를<br/>연구할 수 있는 기록으로.</h1><p>합성 전사문을 비교하고, 수정하고, 내보내 보세요.</p></div>
      <div className="pub-notice"><ShieldCheck size={20}/><span>실제 녹음을 받지 않는 체험입니다. 수정본은 이 브라우저에만 저장됩니다.</span></div>
      <section className="pub-stats" aria-label="검토 현황"><div><small>전체 발화</small><strong>6<span>개</span></strong></div><div><small>합성 모델 불일치</small><strong>2<span>개</span></strong></div><div><small>검토 완료</small><strong>{reviewed}<span>/ 6개</span></strong></div><div><small>실제 MP3 전사</small><strong className="pub-stat-text">PC 전용 앱</strong></div></section>
      <section className="pub-workspace">
        <div className="pub-work-heading"><div><h2><FileText size={19}/> 자유 낙하에 대한 소집단 토의</h2><p>합성 예시 · 실제 ASR 결과 아님</p></div><div className="pub-exports">{(['txt','csv','json'] as const).map(f => <button key={f} onClick={() => download(f)}><Download size={14}/>{f.toUpperCase()}</button>)}</div></div>
        <div className="pub-player"><audio ref={audio} controls src={audioUrl||undefined} aria-label="36초 구간 안내음" onTimeUpdate={() => {if(audio.current){const at=audio.current.currentTime;if(repeat&&at>=(index+1)*6)audio.current.currentTime=index*6;setPosition(audio.current.currentTime);}}}/><span>구간 안내음 · 말소리 아님</span><button aria-pressed={repeat} onClick={() => {setRepeat(!repeat);if(!repeat)play(index*6);}}>선택 구간 반복 {repeat?'켜짐':'꺼짐'}</button></div>
        <div className="pub-editor"><div className="pub-rows" role="region" aria-label="합성 발화 목록">{state.rows.map((r,i) => <button key={i} aria-current={index===i?'true':undefined} className={`${index===i?'selected':''} ${Math.floor(position/6)===i&&position>0?'playing':''}`} onClick={() => choose(i)}><div><span className="pub-avatar">{i%3+1}</span><strong>{r.speaker}</strong><time>{clock(i*6)}</time>{r.reviewed&&<Check size={15}/>}</div><p>{r.text}</p><small>{publicSamples[i].text!==publicSamples[i].candidate?'합성 모델 불일치':'합성 모델 일치'}</small></button>)}</div>
        <div className="pub-detail"><div className="pub-detail-top"><h3>발화 {index+1} 검토</h3><button onClick={() => play(index*6)}>▶ {clock(index*6)} 듣기</button></div>
          <label>화자<input aria-label="화자 수정" value={draft.speaker} maxLength={80} onChange={e => setDraft({...draft,speaker:e.target.value})}/></label>
          <label>전사문<textarea aria-label="전사문 수정" value={draft.text} maxLength={10000} onChange={e => setDraft({...draft,text:e.target.value})}/></label>
          <label className="pub-checkbox"><input type="checkbox" checked={draft.reviewed} onChange={e => setDraft({...draft,reviewed:e.target.checked})}/>검토 완료</label>
          <button className="pub-save" disabled={!dirty} onClick={save}>수정 저장</button>
          <p className="pub-status" role="status">{message || (dirty?'저장하지 않은 수정이 있습니다.':`저장본 v${current.revision}`)}</p>
          <details open><summary>합성 모델 결과 비교</summary><div className="pub-candidate"><small>모델 A · 합성</small><p>{original.text}</p></div><div className="pub-candidate"><small>모델 B · 합성</small><p>{original.candidate}</p></div></details>
        </div></div>
      </section>
      <details className="pub-history"><summary>이 브라우저의 수정 이력 {state.edits.length}개</summary>{state.edits.slice().reverse().map((e,i) => <p key={i}><strong>발화 {e.index+1}</strong> {e.before.text} → {e.after.text}</p>)}</details>
      <section className="pub-how"><h2>실제 전사는 이렇게 진행합니다</h2><div><article><strong>01 · PC에서 파일 선택</strong><p>MP3·WAV를 로컬 전사 앱에 넣습니다.</p></article><article><strong>02 · 로컬 Whisper 전사</strong><p>외부로 전송하지 않고 PC가 처리합니다.</p></article><article><strong>03 · 듣고 검토·저장</strong><p>최초 인식 결과와 수정본을 따로 보존합니다.</p></article></div><p className="pub-footnote">이 공개 체험에는 파일 업로드·실제 ASR·Kiwi 분석·로그인·서버 저장이 연결되지 않습니다. 앱 단축키는 추가하지 않았습니다.</p></section>
    </main><footer>ScienceTalk Studio · 공개 합성 자료 체험</footer>
  </div>;
}
