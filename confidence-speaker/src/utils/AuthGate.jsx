import { useEffect, useState } from "react";
import { onAuthStateChanged } from "firebase/auth";
import { Navigate, useLocation } from "react-router-dom";
import { auth } from "./firebase";
import AppShell from "../components/AppShell";
import ConsentGate from "../components/ConsentGate";
import PilotGate from "../components/PilotGate";
import { Loading } from "../components/ui";

/** Layout route for everything that needs a signed-in, consenting user. */
export default function AuthGate() {
  const [user, setUser] = useState(undefined);
  const location = useLocation();

  useEffect(() => onAuthStateChanged(auth, setUser), []);

  if (user === undefined) return <Loading />;
  if (!user) {
    // Remembered so a shared link (a cohort invite, say) survives signing in.
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }
  return (
    // Keyed: another account on this browser must be asked for its own consent.
    <PilotGate key={user.uid}>
      <ConsentGate>
        <AppShell />
      </ConsentGate>
    </PilotGate>
  );
}
