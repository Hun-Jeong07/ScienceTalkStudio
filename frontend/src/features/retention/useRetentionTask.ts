import { useEffect, useRef, useState } from "react";
export function useRetentionTask() {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const lock = useRef(false),
    alive = useRef(true),
    controller = useRef<AbortController | null>(null),
    writing = useRef(false);
  const pending = useRef({ key: "", id: "" });
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      controller.current?.abort();
    };
  }, []);
  return {
    busy,
    error,
    setError,
    id: (data: unknown) => {
      const key = JSON.stringify(data);
      if (pending.current.key !== key)
        pending.current = { key, id: crypto.randomUUID() };
      return pending.current.id;
    },
    cancelRead: () => {
      if (!writing.current) {
        controller.current?.abort();
        lock.current = false;
        setBusy(false);
      }
    },
    run: async <T>(
      action: (signal: AbortSignal) => Promise<T>,
      apply: (result: T) => void,
      mutation = false,
    ) => {
      if (lock.current) return;
      lock.current = true;
      writing.current = mutation;
      const request = new AbortController();
      controller.current?.abort();
      controller.current = request;
      setBusy(true);
      setError("");
      try {
        const result = await action(request.signal);
        if (alive.current && !request.signal.aborted) {
          apply(result);
          if (mutation) pending.current = { key: "", id: "" };
        }
      } catch (e) {
        if (alive.current && !request.signal.aborted)
          setError(e instanceof Error ? e.message : "요청 처리 실패");
      } finally {
        if (controller.current === request) {
          lock.current = false;
          writing.current = false;
          if (alive.current) setBusy(false);
        }
      }
    },
  };
}
