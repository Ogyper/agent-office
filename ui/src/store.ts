import { useCallback, useEffect, useRef, useState } from "react";
import { getState, listOffices, openEvents, type OfficeInfo, type Snapshot } from "./api";

export function useOffices() {
  const [offices, setOffices] = useState<OfficeInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refresh = useCallback(async () => {
    try { setOffices(await listOffices()); setError(null); } catch (e) { setError((e as Error).message); }
  }, []);
  useEffect(() => { refresh(); }, [refresh]);
  return { offices, error, refresh };
}

/** Live snapshot of one office: refetched (debounced) on every server event. Switching offices closes the old stream. */
export function useOffice(id: string | null) {
  const [snap, setSnap] = useState<Snapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const refresh = useCallback(async () => {
    if (!id) return;
    try { setSnap(await getState(id)); setError(null); } catch (e) { setError((e as Error).message); }
  }, [id]);
  useEffect(() => {
    setSnap(null);
    if (!id) return;
    refresh();
    const close = openEvents(id, () => {
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(refresh, 150);
    });
    const poll = window.setInterval(refresh, 5000); // safety net if the stream drops
    return () => { close(); window.clearInterval(poll); window.clearTimeout(timer.current); };
  }, [id, refresh]);
  return { snap, error, refresh };
}
