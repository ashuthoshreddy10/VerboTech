import { useEffect, useState } from "react";
import { BACKEND_URL } from "../config";

const RETRY_MS = 30_000;

async function serverAnswers() {
  try {
    const res = await fetch(`${BACKEND_URL}/health`, { signal: AbortSignal.timeout(15_000) });
    // A site with no server behind it answers with its own web page instead.
    return Boolean((await res.json()).status);
  } catch {
    return false;
  }
}

/** Says so up front when nothing can be scored, rather than after recording. */
export default function ServerNotice() {
  const [offline, setOffline] = useState(false);

  useEffect(() => {
    let timer;
    let stopped = false;
    const check = async () => {
      const up = await serverAnswers();
      if (stopped) return;
      setOffline(!up);
      if (!up) timer = setTimeout(check, RETRY_MS);
    };
    check();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, []);

  if (!offline) return null;
  return (
    <div className="server-notice" role="status">
      <b>Practice is unavailable right now.</b> You can look around, but recording and scoring will not work until our server is back.
    </div>
  );
}
