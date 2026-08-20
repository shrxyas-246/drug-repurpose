import type { ReactNode } from "react";
import "./layout.css";

interface PageContainerProps {
  children: ReactNode;
  narrow?: boolean;
  className?: string;
}

export function PageContainer({
  children,
  narrow = false,
  className = "",
}: PageContainerProps) {
  return (
    <div className={`page${narrow ? " page--narrow" : ""} ${className}`.trim()}>
      {children}
    </div>
  );
}
