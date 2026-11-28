import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

interface Ctx {
  anonymous: boolean;
  setAnonymous: (v: boolean) => void;
  dark: boolean;
  setDark: (v: boolean) => void;
}
const AppCtx = createContext<Ctx | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [anonymous, setAnonymous] = useState(true);
  const [dark, setDark] = useState(false);
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
  }, [dark]);
  return (
    <AppCtx.Provider value={{ anonymous, setAnonymous, dark, setDark }}>{children}</AppCtx.Provider>
  );
}
export function useApp() {
  const c = useContext(AppCtx);
  if (!c) throw new Error("useApp outside AppProvider");
  return c;
}
