import { useEffect, useState } from "react";
import { api } from "./api";

/**
 * Server UI flags from GET /config/public (no auth):
 *   { demo_mode, reset_data_allowed }
 * Returns null while loading. On error it fails closed: no demo credentials,
 * no data-wipe button.
 */
export function useServerFlags() {
  const [flags, setFlags] = useState(null);
  useEffect(() => {
    let alive = true;
    api.get("/config/public")
      .then((r) => {
        if (!alive) return;
        setFlags({
          demo_mode: r.data?.demo_mode === true,
          reset_data_allowed: r.data?.reset_data_allowed === true,
        });
      })
      .catch(() => { if (alive) setFlags({ demo_mode: false, reset_data_allowed: false }); });
    return () => { alive = false; };
  }, []);
  return flags;
}

/** true / false once known, null while loading. */
export function useDemoMode() {
  const flags = useServerFlags();
  return flags ? flags.demo_mode : null;
}
