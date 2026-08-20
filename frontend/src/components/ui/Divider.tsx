import "./ui.css";

export function Divider({ strong = false }: { strong?: boolean }) {
  return <hr className={`divider${strong ? " divider--strong" : ""}`} />;
}
