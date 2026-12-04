export const publicSamples = [
  {speaker:'화자 1',text:'무거운 물체가 가벼운 물체보다 먼저 떨어질 것 같아.',candidate:'무거운 물체가 가벼운 물체보다 먼저 떨어질 것 같아.'},
  {speaker:'화자 2',text:'그런데 공기 저항이 없으면 같이 떨어지지 않을까?',candidate:'그런데 공기 저항이 있으면 같이 떨어지지 않을까?'},
  {speaker:'화자 3',text:'중력 가속도는 초당 약 9.8미터씩 속도가 증가한다는 뜻이야.',candidate:'중력 가속도는 초당 약 98미터씩 속도가 증가한다는 뜻이야.'},
  {speaker:'화자 1',text:'그러면 질량보다 공기 저항을 먼저 비교해야겠네.',candidate:'그러면 질량보다 공기 저항을 먼저 비교해야겠네.'},
  {speaker:'화자 2',text:'같은 높이에서 동시에 놓고 시간을 재 보자.',candidate:'같은 높이에서 동시에 놓고 시간을 재 보자.'},
  {speaker:'화자 3',text:'결과가 예상과 다르면 이유를 다시 토의해 보자.',candidate:'결과가 예상과 다르면 이유를 다시 토의해 보자.'},
] as const;
export type DemoRow = {text:string;speaker:string;reviewed:boolean;revision:number};
export type DemoState = {schema:1;rows:DemoRow[];edits:Array<{index:number;before:DemoRow;after:DemoRow;at:string}>};
export const publicStorageKey='sciencetalk-public-demo-v1';
export function initialDemo():DemoState {
  return {schema:1,rows:publicSamples.map(s => ({text:s.text,speaker:s.speaker,reviewed:false,revision:1})),edits:[]};
}
export function loadDemo():DemoState {
  try {
    const value=JSON.parse(localStorage.getItem(publicStorageKey)||'null');
    if(value?.schema===1 && Array.isArray(value.rows) && value.rows.length===6 && value.rows.every((r:DemoRow) => typeof r.text==='string' && r.text.length<=10000 && typeof r.speaker==='string' && r.speaker.length<=80 && typeof r.reviewed==='boolean' && Number.isSafeInteger(r.revision)) && Array.isArray(value.edits) && value.edits.length<=500) return value;
  } catch { /* Keep the untouched public fixture available if browser storage is unavailable. */ }
  return initialDemo();
}
export function saveDemo(state:DemoState,index:number,draft:DemoRow):DemoState {
  if(draft.text.length>10000 || !draft.speaker.trim() || draft.speaker.length>80) throw new Error('발화와 화자 입력을 확인하세요.');
  const after={...draft,revision:state.rows[index].revision+1};
  const next:DemoState={schema:1,rows:state.rows.map((r,i) => i===index?after:r),edits:[...state.edits,{index,before:{...state.rows[index]},after,at:new Date().toISOString()}].slice(-500)};
  // Save first: a quota/storage failure must not be reported as successful persistence.
  localStorage.setItem(publicStorageKey,JSON.stringify(next));
  return next;
}
export function demoExport(state:DemoState,format:'txt'|'csv'|'json') {
  if(format==='json') return JSON.stringify({source:'공개 합성 체험 · 실제 ASR 결과 아님',original:publicSamples,review:state},null,2);
  if(format==='txt') return '공개 합성 체험 · 실제 ASR 결과 아님\n'+state.rows.map((r,i) => `[00:${String(i*6).padStart(2,'0')}] ${r.speaker}: ${r.text}`).join('\n');
  const quote=(v:string) => '"'+(/^\s*[=+@\-\t\r]/.test(v)?"'":'')+v.replaceAll('"','""')+'"';
  return '\uFEFF'+[['시작(초)','화자','수정본','검토 완료','출처'],...state.rows.map((r,i) => [String(i*6),r.speaker,r.text,r.reviewed?'예':'아니요','공개 합성 체험'])].map(row => row.map(quote).join(',')).join('\r\n');
}
export function publicGuideAudio():Uint8Array<ArrayBuffer> {
  // Locally generated quiet guide tones, not speech or recognition output.
  const bytes=new Uint8Array(44+36*16000*2),view=new DataView(bytes.buffer);
  const ascii=(at:number,s:string) => {for(let i=0;i<s.length;i++)bytes[at+i]=s.charCodeAt(i);};
  ascii(0,'RIFF');view.setUint32(4,bytes.length-8,true);ascii(8,'WAVEfmt ');view.setUint32(16,16,true);
  view.setUint16(20,1,true);view.setUint16(22,1,true);view.setUint32(24,16000,true);view.setUint32(28,32000,true);view.setUint16(32,2,true);view.setUint16(34,16,true);ascii(36,'data');view.setUint32(40,bytes.length-44,true);
  for(let i=0;i<36*16000;i++){const within=i%(6*16000);if(within<7200)view.setInt16(44+i*2,Math.trunc((20-Math.abs(within%80-40))*Math.min(80,within,7200-within)/2),true);}
  return bytes;
}
