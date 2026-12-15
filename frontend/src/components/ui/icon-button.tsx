import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/** A small square button with only an icon; its label is read out and shown as a tooltip. */
export function IconButton({
  label,
  disabled,
  onClick,
  danger,
  id,
  children,
}: {
  label: string;
  disabled?: boolean;
  onClick: () => void;
  danger?: boolean;
  id?: string;
  children: ReactNode;
}) {
  return (
    <button
      id={id}
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      title={label}
      className={cn(
        "inline-flex size-9 items-center justify-center rounded-lg text-stone-500 transition-colors disabled:pointer-events-none disabled:opacity-30",
        danger ? "hover:bg-red-50 hover:text-red-700" : "hover:bg-stone-100 hover:text-stone-900",
      )}
    >
      {children}
    </button>
  );
}
