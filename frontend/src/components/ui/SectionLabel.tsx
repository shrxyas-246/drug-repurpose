import "./ui.css";

interface SectionLabelProps {
  index?: string;
  children: string;
  id?: string;
}

/** Small mono eyebrow used to open every section. */
export function SectionLabel({ index, children, id }: SectionLabelProps) {
  return (
    <p className="section-label" id={id}>
      {index && <span className="section-label__index">{index}</span>}
      <span>{children}</span>
    </p>
  );
}
