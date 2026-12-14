import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { afterEach, expect, it, vi } from "vitest";

type WorkerFetch = (
  input: RequestInfo | URL,
  init?: RequestInit,
) => Promise<Response>;

function runWorker(fetcher: WorkerFetch) {
  const listeners = new Map<string, (event: unknown) => void>();
  const client = {
    postMessage: (
      data: { refresh?: boolean },
      ports: Array<{ postMessage: (value: unknown) => void }>,
    ) => {
      ports[0].postMessage({
        token: data.refresh ? "worker-refreshed-token" : "worker-test-token",
        apiBase: "https://api.example",
      });
    },
  };
  class Channel {
    port1 = {
      onmessage: null as ((event: { data: unknown }) => void) | null,
      close: vi.fn(),
    };
    port2 = {
      postMessage: (data: unknown) => this.port1.onmessage?.({ data }),
    };
  }
  const cacheStorage = {
    open: vi.fn(),
    match: vi.fn(),
    delete: vi.fn(),
  };
  const self = {
    location: { origin: "https://studio.example" },
    clients: {
      get: vi.fn(async () => client),
      claim: vi.fn(async () => undefined),
    },
    addEventListener: (type: string, listener: (event: unknown) => void) =>
      listeners.set(type, listener),
    skipWaiting: vi.fn(async () => undefined),
  };
  const source = readFileSync("public/audio-range-sw.js", "utf8");
  runInNewContext(source, {
    self,
    URL,
    Headers,
    Response,
    MessageChannel: Channel,
    fetch: fetcher,
    caches: cacheStorage,
    setTimeout,
    clearTimeout,
  });
  return { listeners, self, cacheStorage };
}

afterEach(() => vi.unstubAllGlobals());

it("forwards a bounded authenticated Range and relays 206 without buffering or caching", async () => {
  const calls: Array<{ url: string; options: RequestInit }> = [];
  const fetcher = vi.fn(
    async (input: RequestInfo | URL, options: RequestInit = {}) => {
      calls.push({ url: String(input), options });
      return new Response(new Uint8Array([1, 2, 3]), {
        status: 206,
        headers: {
          "Accept-Ranges": "bytes",
          "Content-Length": "3",
          "Content-Range": "bytes 4-6/9000000",
          "Content-Type": "audio/mpeg",
        },
      });
    },
  );
  const { listeners } = runWorker(fetcher);
  const fetchHandler = listeners.get("fetch")!;
  let responsePromise!: Promise<Response>;
  fetchHandler({
    request: new Request(
      "https://studio.example/__private_audio/p%2F1/j%20one",
      { headers: { Range: "bytes=4-6" } },
    ),
    clientId: "test-client",
    respondWith: (result: Promise<Response>) => {
      responsePromise = result;
    },
  });
  const response = await responsePromise;
  expect(fetcher).toHaveBeenCalledTimes(1);
  const { url, options } = calls[0];
  expect(url).toBe(
    "https://api.example/api/v1/projects/p%2F1/jobs/j%20one/audio",
  );
  const requestHeaders = new Headers(options.headers);
  expect(requestHeaders.get("Authorization")).toBe(
    "Bearer worker-test-token",
  );
  expect(requestHeaders.get("Range")).toBe("bytes=4-6");
  expect(options.cache).toBe("no-store");
  expect(options.credentials).toBe("omit");
  expect(options.redirect).toBe("error");
  expect(url).not.toContain("worker-test-token");
  expect(response.status).toBe(206);
  expect(response.headers.get("Content-Range")).toBe("bytes 4-6/9000000");
  expect(response.headers.get("Cache-Control")).toBe("no-store");
  expect(new Uint8Array(await response.arrayBuffer())).toEqual(
    new Uint8Array([1, 2, 3]),
  );
});

it("uses an open-ended initial range compatible with the previous backend", async () => {
  const calls: Array<{ url: string; options: RequestInit }> = [];
  const fetcher = vi.fn(
    async (input: RequestInfo | URL, options: RequestInit = {}) => {
      calls.push({ url: String(input), options });
      return new Response(new Uint8Array([1, 2, 3]), {
        status: 206,
        headers: {
          "Accept-Ranges": "bytes",
          "Content-Length": "3",
          "Content-Range": "bytes 0-2/3",
        },
      });
    },
  );
  const { listeners } = runWorker(fetcher);
  const fetchHandler = listeners.get("fetch")!;
  let responsePromise!: Promise<Response>;
  fetchHandler({
    request: new Request(
      "https://studio.example/__private_audio/project/job",
    ),
    clientId: "test-client",
    respondWith: (result: Promise<Response>) => {
      responsePromise = result;
    },
  });
  await responsePromise;
  expect(new Headers(calls[0].options.headers).get("Range")).toBe("bytes=0-");
});

it("activates immediately, claims clients, and never opens a Cache Storage cache", async () => {
  const { listeners, self, cacheStorage } = runWorker(
    vi.fn(async () => new Response(null, { status: 404 })),
  );
  const installWait = vi.fn();
  const activateWait = vi.fn();

  listeners.get("install")!({ waitUntil: installWait });
  listeners.get("activate")!({ waitUntil: activateWait });

  expect(self.skipWaiting).toHaveBeenCalledTimes(1);
  expect(self.clients.claim).toHaveBeenCalledTimes(1);
  expect(installWait).toHaveBeenCalledTimes(1);
  expect(activateWait).toHaveBeenCalledTimes(1);
  expect(cacheStorage.open).not.toHaveBeenCalled();
  expect(cacheStorage.match).not.toHaveBeenCalled();
  expect(cacheStorage.delete).not.toHaveBeenCalled();
});

it("refreshes the bearer token once after an upstream 401", async () => {
  const headers: Headers[] = [];
  const fetcher = vi.fn(
    async (_input: RequestInfo | URL, options: RequestInit = {}) => {
      headers.push(new Headers(options.headers));
      return headers.length === 1
        ? new Response(null, { status: 401 })
        : new Response(new Uint8Array([1]), {
            status: 206,
            headers: {
              "Accept-Ranges": "bytes",
              "Content-Length": "1",
              "Content-Range": "bytes 0-0/10",
            },
          });
    },
  );
  const { listeners } = runWorker(fetcher);
  const fetchHandler = listeners.get("fetch")!;
  let responsePromise!: Promise<Response>;
  fetchHandler({
    request: new Request(
      "https://studio.example/__private_audio/project/job",
    ),
    clientId: "test-client",
    respondWith: (result: Promise<Response>) => {
      responsePromise = result;
    },
  });
  const response = await responsePromise;
  expect(response.status).toBe(206);
  expect(fetcher).toHaveBeenCalledTimes(2);
  expect(headers[0].get("Authorization")).toBe("Bearer worker-test-token");
  expect(headers[1].get("Authorization")).toBe(
    "Bearer worker-refreshed-token",
  );
});

it("returns 401 after one refresh when authentication remains expired", async () => {
  const fetcher = vi.fn(
    async (_input: RequestInfo | URL, _options?: RequestInit) =>
      new Response(null, { status: 401 }),
  );
  const { listeners } = runWorker(fetcher);
  const fetchHandler = listeners.get("fetch")!;
  let responsePromise!: Promise<Response>;
  fetchHandler({
    request: new Request(
      "https://studio.example/__private_audio/project/job",
    ),
    clientId: "test-client",
    respondWith: (result: Promise<Response>) => {
      responsePromise = result;
    },
  });

  const response = await responsePromise;

  expect(response.status).toBe(401);
  expect(response.headers.get("Cache-Control")).toBe("no-store");
  expect(fetcher).toHaveBeenCalledTimes(2);
  for (const [url] of fetcher.mock.calls)
    expect(String(url)).not.toContain("worker-");
});

it("rejects an oversized successful response instead of relaying a whole file", async () => {
  const { listeners } = runWorker(
    vi.fn(async () =>
      new Response(new Uint8Array([1]), {
        status: 200,
        headers: { "Content-Length": String(4 * 1024 * 1024 + 1) },
      }),
    ),
  );
  const fetchHandler = listeners.get("fetch")!;
  let responsePromise!: Promise<Response>;
  fetchHandler({
    request: new Request(
      "https://studio.example/__private_audio/project/job",
    ),
    clientId: "test-client",
    respondWith: (result: Promise<Response>) => {
      responsePromise = result;
    },
  });
  const response = await responsePromise;
  expect(response.status).toBe(502);
  await expect(response.json()).resolves.toEqual({
    detail: "원본 음성 응답 범위를 확인할 수 없습니다.",
  });
});

it("rejects a malformed 206 response before the media element receives it", async () => {
  const { listeners } = runWorker(
    vi.fn(async () =>
      new Response(new Uint8Array([1, 2, 3]), {
        status: 206,
        headers: {
          "Accept-Ranges": "bytes",
          "Content-Length": "3",
          "Content-Range": "bytes 4-9/20",
        },
      }),
    ),
  );
  const fetchHandler = listeners.get("fetch")!;
  let responsePromise!: Promise<Response>;
  fetchHandler({
    request: new Request(
      "https://studio.example/__private_audio/project/job",
      { headers: { Range: "bytes=4-6" } },
    ),
    clientId: "test-client",
    respondWith: (result: Promise<Response>) => {
      responsePromise = result;
    },
  });
  const response = await responsePromise;
  expect(response.status).toBe(502);
});
