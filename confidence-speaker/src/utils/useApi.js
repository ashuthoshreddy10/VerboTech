import { useCallback, useEffect, useState } from "react";
import { api } from "./apiClient";

/** Load one GET endpoint: `{ data, error, reload, setData }`. */
export function useApi(path) {
  const [state, setState] = useState({ path: null, data: null, error: "" });
  const [turn, setTurn] = useState(0);

  useEffect(() => {
    let active = true;
    api(path).then(
      (data) => active && setState({ path, data, error: "" }),
      (err) => active && setState({ path, data: null, error: err.message })
    );
    return () => {
      active = false;
    };
  }, [path, turn]);

  const reload = useCallback(() => setTurn((n) => n + 1), []);
  const setData = useCallback((data) => setState({ path, data, error: "" }), [path]);
  // What belongs to another path is not shown for this one.
  const current = state.path === path;
  return { data: current ? state.data : null, error: current ? state.error : "", reload, setData };
}
