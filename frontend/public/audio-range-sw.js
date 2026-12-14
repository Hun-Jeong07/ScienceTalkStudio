const AUDIO_PREFIX = "/__private_audio/";
const MAX_RANGE_BYTES = 4 * 1024 * 1024;
const RESPONSE_HEADERS = [
  "accept-ranges",
  "content-disposition",
  "content-length",
  "content-range",
  "content-type",
];

self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (
    url.origin === self.location.origin &&
    url.pathname.startsWith(AUDIO_PREFIX)
  )
    event.respondWith(streamAudio(event.request, event.clientId, url.pathname));
});

function failure(status, detail) {
  return new Response(JSON.stringify({ detail }), {
    status,
    headers: {
      "Cache-Control": "no-store",
      "Content-Type": "application/json",
      "X-Content-Type-Options": "nosniff",
    },
  });
}

async function requestAuth(client, refresh) {
  const channel = new MessageChannel();
  const auth = new Promise((resolve, reject) => {
    const timeout = setTimeout(() => {
      channel.port1.close();
      reject(new Error("auth_timeout"));
    }, 10000);
    channel.port1.onmessage = (event) => {
      clearTimeout(timeout);
      channel.port1.close();
      resolve(event.data);
    };
  });
  client.postMessage(
    { type: "audio-auth-request", refresh },
    [channel.port2],
  );
  return auth;
}

async function streamAudio(originalRequest, clientId, pathname) {
  const parts = pathname.split("/");
  if (parts.length !== 4 || parts[1] !== "__private_audio")
    return failure(404, "원본 음성을 찾을 수 없습니다.");
  let projectId;
  let jobId;
  try {
    projectId = decodeURIComponent(parts[2]);
    jobId = decodeURIComponent(parts[3]);
  } catch {
    return failure(404, "원본 음성을 찾을 수 없습니다.");
  }
  if (!projectId || !jobId || originalRequest.method !== "GET")
    return failure(404, "원본 음성을 찾을 수 없습니다.");

  const client = await self.clients.get(clientId);
  if (!client) return failure(401, "인증을 확인할 수 없습니다.");
  try {
    let auth = await requestAuth(client, false);
    if (!auth || typeof auth.apiBase !== "string" || !auth.token)
      return failure(401, "로그인이 필요합니다.");
    let target = audioApiUrl(auth.apiBase, projectId, jobId);
    let upstream = await fetchAudio(originalRequest, target, auth.token);
    if (upstream.status === 401) {
      auth = await requestAuth(client, true);
      if (!auth || typeof auth.apiBase !== "string" || !auth.token)
        return failure(401, "로그인이 필요합니다.");
      target = audioApiUrl(auth.apiBase, projectId, jobId);
      upstream = await fetchAudio(originalRequest, target, auth.token);
    }
    return relay(upstream);
  } catch {
    return failure(502, "원본 음성을 불러오지 못했습니다.");
  }
}

function audioApiUrl(apiBase, projectId, jobId) {
  const base = new URL(apiBase || self.location.origin, self.location.origin);
  if (
    !["http:", "https:"].includes(base.protocol) ||
    base.username ||
    base.password ||
    base.search ||
    base.hash
  )
    throw new Error("invalid_api_base");
  return `${base.origin}${base.pathname.replace(/\/$/, "")}/api/v1/projects/${encodeURIComponent(projectId)}/jobs/${encodeURIComponent(jobId)}/audio`;
}

function fetchAudio(originalRequest, target, token) {
  const headers = new Headers();
  const range = originalRequest.headers.get("Range");
  headers.set("Authorization", `Bearer ${token}`);
  // The previous backend accepts an open-ended range and applies its own 4 MiB
  // cap. An explicit 4 MiB end is outside small files on that revision.
  headers.set("Range", range || "bytes=0-");
  return fetch(target, {
    method: "GET",
    headers,
    mode: "cors",
    credentials: "omit",
    cache: "no-store",
    redirect: "error",
    signal: originalRequest.signal,
  });
}

function relay(upstream) {
  const invalid = validateAudioResponse(upstream);
  if (invalid) return invalid;
  const headers = new Headers();
  for (const name of RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value !== null) headers.set(name, value);
  }
  headers.set("Cache-Control", "no-store");
  headers.set("X-Content-Type-Options", "nosniff");
  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers,
  });
}

function validateAudioResponse(upstream) {
  if (!upstream.ok) return null;
  const lengthValue = upstream.headers.get("content-length");
  if (!lengthValue || !/^\d+$/.test(lengthValue))
    return failure(502, "원본 음성 응답 크기를 확인할 수 없습니다.");
  const length = Number(lengthValue);
  if (!Number.isSafeInteger(length) || length <= 0 || length > MAX_RANGE_BYTES)
    return failure(502, "원본 음성 응답 범위를 확인할 수 없습니다.");
  if (upstream.status === 200) return null;
  if (upstream.status !== 206)
    return failure(502, "원본 음성 응답 범위를 확인할 수 없습니다.");
  if (upstream.headers.get("accept-ranges")?.toLowerCase() !== "bytes")
    return failure(502, "원본 음성 응답 범위를 확인할 수 없습니다.");
  const match = /^bytes (\d+)-(\d+)\/(\d+)$/.exec(
    upstream.headers.get("content-range") || "",
  );
  if (!match)
    return failure(502, "원본 음성 응답 범위를 확인할 수 없습니다.");
  const start = Number(match[1]);
  const end = Number(match[2]);
  const total = Number(match[3]);
  if (
    ![start, end, total].every(Number.isSafeInteger) ||
    start < 0 ||
    end < start ||
    end >= total ||
    end - start + 1 !== length
  )
    return failure(502, "원본 음성 응답 범위를 확인할 수 없습니다.");
  return null;
}
