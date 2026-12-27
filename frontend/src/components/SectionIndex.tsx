/**
 * The "01" to "08" label that sits before a section's heading. Decorative (the rail and the
 * heading carry the meaning), so it is hidden from assistive technology and never changes a
 * heading's accessible name.
 */
export function SectionIndex({ value }: { value: string | undefined }) {
  if (value === undefined) {
    return null;
  }
  return (
    <span className="eyebrow-index" aria-hidden="true">
      {value}
    </span>
  );
}
