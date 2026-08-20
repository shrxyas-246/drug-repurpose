import { useTheme } from "@/hooks/useTheme";
import "./ui.css";

export function ThemeToggle() {
  const { theme, toggle } = useTheme();
  const next = theme === "dark" ? "light" : "dark";

  return (
    <button
      type="button"
      className="button button--ghost"
      onClick={toggle}
      aria-label={`Switch to ${next} theme`}
      title={`Switch to ${next} theme`}
    >
      <span className="mono" style={{ color: "inherit" }}>
        {theme === "dark" ? "DARK" : "LIGHT"}
      </span>
    </button>
  );
}
