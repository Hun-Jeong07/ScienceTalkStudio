import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import type { OriginalAudioInfo, Segment } from "../types";

export const MAX_PLAYBACK_BYTES = 100 * 1024 * 1024;

export function segmentRange(
  segment: Pick<Segment, "start_ms" | "end_ms">,
  duration: number,
) {
  const { start_ms: start, end_ms: end } = segment;
  if (
    start === null ||
    end === null ||
    !Number.isFinite(start) ||
    !Number.isFinite(end) ||
    start < 0 ||
    end <= start ||
    !Number.isFinite(duration) ||
    duration <= 0 ||
    start / 1000 >= duration
  )
    return null;
  return { start: start / 1000, end: Math.min(end / 1000, duration) };
}

export function validateAudioInfo(info: OriginalAudioInfo, hash: string) {
  if (
    !Number.isSafeInteger(info.size_bytes) ||
    info.size_bytes <= 0 ||
    info.size_bytes > MAX_PLAYBACK_BYTES ||
    !Number.isFinite(info.duration_seconds) ||
    info.duration_seconds <= 0 ||
    !["mp3", "wav"].includes(info.format) ||
    !/^[a-f0-9]{64}$/.test(hash)
  )
    throw new Error(
      "이 원본 음성은 브라우저 재생 한도(100MiB)를 초과하거나 정보가 올바르지 않습니다.",
    );
}

export async function readOriginalAudio(
  response: Response,
  info: OriginalAudioInfo,
  expectedHash: string,
  signal: AbortSignal,
) {
  validateAudioInfo(info, expectedHash);
  const expectedType = info.format === "mp3" ? "audio/mpeg" : "audio/wav";
  if (
    response.headers.get("content-type")?.split(";")[0] !== expectedType ||
    !response.body
  )
    throw new Error("원본 음성 응답 형식이 다릅니다.");
  const reader = response.body.getReader();
  const chunks: ArrayBuffer[] = [];
  const hash = sha256.create();
  let received = 0;
  try {
    while (true) {
      signal.throwIfAborted();
      const { done, value } = await reader.read();
      signal.throwIfAborted();
      if (done) break;
      received += value.byteLength;
      if (received > info.size_bytes || received > MAX_PLAYBACK_BYTES)
        throw new Error("원본 음성 크기 한도를 초과했습니다.");
      hash.update(value);
      chunks.push(new Uint8Array(value).buffer);
    }
    if (
      received !== info.size_bytes ||
      bytesToHex(hash.digest()) !== expectedHash
    )
      throw new Error("원본 음성의 크기 또는 해시가 다릅니다.");
    return new Blob(chunks, { type: expectedType });
  } catch (error) {
    await reader.cancel().catch(() => {});
    throw error;
  } finally {
    reader.releaseLock();
  }
}
