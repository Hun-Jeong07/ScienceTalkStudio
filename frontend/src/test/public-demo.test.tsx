import {fireEvent,render,screen} from '@testing-library/react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import PublicDemo from '../PublicDemo';
import {demoExport,initialDemo,loadDemo,publicGuideAudio,publicSamples,publicStorageKey,saveDemo} from '../services/public-demo';

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal('fetch',vi.fn(() => {throw new Error('Network must not be used by the public demo');}));
  vi.stubGlobal('URL',class extends URL {static createObjectURL(){return 'blob:public-audio-fixture';}static revokeObjectURL(){}});
});
afterEach(() => {vi.unstubAllGlobals();localStorage.clear();});

it('공개 화면에는 업로드가 없으며 수정은 방문자 브라우저에만 저장한다',() => {
  render(<PublicDemo/>);
  expect(document.querySelector('input[type=file]')).toBeNull();
  expect(screen.getByText(/실제 녹음을 받지 않는 체험/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('전사문 수정'),{target:{value:'공개 합성 수정문'}});
  fireEvent.click(screen.getByRole('button',{name:'수정 저장'}));
  expect(screen.getByRole('status')).toHaveTextContent('이 브라우저에 저장했습니다.');
  expect(loadDemo().rows[0].text).toBe('공개 합성 수정문');
  expect(fetch).not.toHaveBeenCalled();
});

it('최초 합성 결과와 수정 이력을 분리하고 JSON/CSV/TXT 출처를 유지한다',() => {
  const state=initialDemo(),next=saveDemo(state,0,{...state.rows[0],text:' =1+2',reviewed:true});
  expect(state.rows[0].text).toBe(publicSamples[0].text);
  expect(next.edits[0].before.text).toBe(publicSamples[0].text);
  expect(JSON.parse(demoExport(next,'json')).original[0].text).toBe(publicSamples[0].text);
  expect(demoExport(next,'csv')).toContain('"\' =1+2"');
  expect(demoExport(next,'txt')).toContain('실제 ASR 결과 아님');
  expect(fetch).not.toHaveBeenCalled();
});

it('저장 실패를 성공으로 보고하지 않고 손상된 저장본은 합성 원본으로 연다',() => {
  localStorage.setItem(publicStorageKey,'{"schema":99}');
  expect(loadDemo()).toEqual(initialDemo());
  const setter=vi.spyOn(Storage.prototype,'setItem').mockImplementation(() => {throw new Error('quota');});
  const state=initialDemo();
  expect(() => saveDemo(state,0,{...state.rows[0],text:'public'})).toThrow('quota');
  expect(state.rows[0].revision).toBe(1);
  setter.mockRestore();
});

it('구간 안내음은 음성 입력 없이 브라우저에서 만드는 36초 WAV다',() => {
  const data=publicGuideAudio(),view=new DataView(data.buffer);
  expect(new TextDecoder().decode(data.subarray(0,4))).toBe('RIFF');
  expect(view.getUint32(40,true)/32000).toBe(36);
  expect(fetch).not.toHaveBeenCalled();
});
