import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import LocalTranscription from '../LocalTranscription';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); document.head.innerHTML=''; });

it('파일 선택만으로 시작하지 않으며 사용자 버튼으로 같은 PC에만 업로드한다', async () => {
  document.head.innerHTML='<meta name="local-asr-token" content="public-test-token">';
  const localFetch=vi.fn(async (path: string, init?: RequestInit) => {
    expect(path.startsWith('/api/local/')).toBe(true);
    expect(new Headers(init?.headers).get('X-Local-Token')).toBe('public-test-token');
    expect(init?.credentials).toBe('omit');
    if (init?.method==='POST') throw new Error('public upload boundary checked');
    return new Response(JSON.stringify({items:[],model_ready:true}));
  });
  vi.stubGlobal('fetch',localFetch);
  render(<LocalTranscription />);
  const start=screen.getByRole('button',{name:'로컬 전사 시작'});
  await screen.findByText(/모델 준비됨/);
  expect(start).toBeDisabled();
  fireEvent.change(screen.getByLabelText('전사할 MP3 또는 WAV'),{target:{files:[new File(['public fixture'],'public.mp3',{type:'audio/mpeg'})]}});
  expect(start).toBeEnabled();
  expect(localFetch.mock.calls.every(([,init]) => init?.method!=='POST')).toBe(true);
  expect(screen.queryByText(/OpenRouter|Google STT|Cloudflare/)).not.toBeInTheDocument();
  fireEvent.click(start);
  await waitFor(() => expect(localFetch.mock.calls.some(([,init]) => init?.method==='POST')).toBe(true));
  await screen.findByRole('alert');
});

it('새로 열린 화면은 저장된 작업을 자동으로 전사하거나 읽지 않는다', async () => {
  const localFetch=vi.fn(async (_path: string, _init?: RequestInit) => new Response(JSON.stringify({items:[{id:'public-job',file_name:'public.wav',status:'COMPLETED'}],model_ready:true})));
  vi.stubGlobal('fetch',localFetch);
  render(<LocalTranscription />);
  await screen.findByRole('button',{name:/public.wav/});
  expect(localFetch).toHaveBeenCalledTimes(1);
  expect(localFetch.mock.calls[0][0]).toBe('/api/local/jobs');
});
