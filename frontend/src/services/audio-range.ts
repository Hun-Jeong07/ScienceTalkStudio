import { getToken } from "./auth-token";

type AudioAuthRequest = { type: "audio-auth-request"; refresh?: boolean };
type AudioAuthResponse = { token: string | null; apiBase: string };

let registered: Promise<void> | null = null;
let configuredApiBase = "";
let bridgeInstalled = false;

function installAuthBridge() {
  if (bridgeInstalled) return;
  navigator.serviceWorker.addEventListener(
    "message",
    (event: MessageEvent<AudioAuthRequest>) => {
      if (
        event.origin !== window.location.origin ||
        !event.source ||
        !("scriptURL" in event.source) ||
        event.source.scriptURL !==
          new URL("/audio-range-sw.js", window.location.href).href ||
        event.data?.type !== "audio-auth-request"
      )
        return;
      const port = event.ports[0];
      if (!port) return;
      void getToken(Boolean(event.data.refresh))
        .then((token) => {
          const response: AudioAuthResponse = {
            token,
            apiBase: configuredApiBase,
          };
          port.postMessage(response);
          port.close();
        })
        .catch(() => {
          port.postMessage({ token: null, apiBase: configuredApiBase });
          port.close();
        });
    },
  );
  bridgeInstalled = true;
}

function waitForController() {
  if (navigator.serviceWorker.controller) return Promise.resolve();
  return new Promise<void>((resolve, reject) => {
    const timeout = window.setTimeout(() => {
      navigator.serviceWorker.removeEventListener("controllerchange", changed);
      reject(new Error("인증된 오디오 연결을 준비하지 못했습니다."));
    }, 15000);
    function changed() {
      if (!navigator.serviceWorker.controller) return;
      window.clearTimeout(timeout);
      navigator.serviceWorker.removeEventListener("controllerchange", changed);
      resolve();
    }
    navigator.serviceWorker.addEventListener("controllerchange", changed);
    changed();
  });
}

async function awaitWithAbort<T>(promise: Promise<T>, signal?: AbortSignal) {
  if (!signal) return promise;
  signal.throwIfAborted();
  return new Promise<T>((resolve, reject) => {
    const cleanup = () => signal.removeEventListener("abort", aborted);
    const aborted = () => {
      cleanup();
      reject(signal.reason ?? new DOMException("Aborted", "AbortError"));
    };
    signal.addEventListener("abort", aborted, { once: true });
    promise.then(
      (value) => {
        cleanup();
        resolve(value);
      },
      (error) => {
        cleanup();
        reject(error);
      },
    );
  });
}

export async function originalAudioUrl(
  projectId: string,
  jobId: string,
  apiBase: string,
  signal?: AbortSignal,
) {
  if (!("serviceWorker" in navigator))
    throw new Error("이 브라우저는 인증된 오디오 스트리밍을 지원하지 않습니다.");
  configuredApiBase = apiBase;
  installAuthBridge();
  if (!registered) {
    registered = navigator.serviceWorker
      .register("/audio-range-sw.js", { scope: "/", updateViaCache: "none" })
      .then(() => navigator.serviceWorker.ready)
      .then(() => waitForController())
      .catch((error) => {
        registered = null;
        throw error;
      });
  }
  await awaitWithAbort(registered, signal);
  signal?.throwIfAborted();
  return `/__private_audio/${encodeURIComponent(projectId)}/${encodeURIComponent(jobId)}`;
}
