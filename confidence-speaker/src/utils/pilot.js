import { createContext, useContext } from "react";

/** What this account may do: `{ admin, rater }`. */
export const PilotContext = createContext({ admin: false, rater: false });
export const usePilot = () => useContext(PilotContext);
