import * as React from "react";

export type Theme = "light" | "dark" | "system";
const KEY = "gtfsrepair-theme";
const dark = () => matchMedia("(prefers-color-scheme: dark)");

function kept(): Theme {
  try {
    const value = localStorage.getItem(KEY);
    return value === "light" || value === "dark" ? value : "system";
  } catch {
    return "system";
  }
}

const ThemeContext = React.createContext<{
  theme: Theme;
  resolved: "light" | "dark";
  setTheme: (theme: Theme) => void;
}>({ theme: "system", resolved: "light", setTheme: () => {} });

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [theme, setTheme] = React.useState<Theme>(kept);
  const [system, setSystem] = React.useState(() => (dark().matches ? "dark" : "light"));
  React.useEffect(() => {
    const query = dark();
    const change = () => setSystem(query.matches ? "dark" : "light");
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, []);
  const resolved = theme === "system" ? (system as "light" | "dark") : theme;
  React.useEffect(() => {
    document.documentElement.classList.toggle("dark", resolved === "dark");
  }, [resolved]);
  const choose = React.useCallback((next: Theme) => {
    setTheme(next);
    try {
      if (next === "system") localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, next);
    } catch {
      // A browser without storage keeps the choice for this page only.
    }
  }, []);
  const value = React.useMemo(() => ({ theme, resolved, setTheme: choose }), [theme, resolved, choose]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export const useTheme = () => React.useContext(ThemeContext);
