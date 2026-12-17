import type { ReactNode } from "react";

/** A small icon button inside a chip (move, remove); its label is read out and shown as a tooltip. */
export function ChipButton({ label, disabled, onClick, children }: { label: string; disabled: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      title={label}
      className="inline-flex size-8 items-center justify-center rounded-md text-stone-500 hover:bg-black/5 hover:text-stone-900 disabled:pointer-events-none disabled:opacity-30"
    >
      {children}
    </button>
  );
}
