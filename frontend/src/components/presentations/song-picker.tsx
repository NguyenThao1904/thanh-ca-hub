import { FileUp, Pencil, Search, X } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { Link } from "react-router";
import { useChosenSong, useSongs } from "@/api/queries";
import type { SongListItem, SongRef } from "@/api/types";
import { PresentationStatus } from "@/components/lyrics/presentation-status";
import { LocationBadge } from "@/components/songs/location-badge";
import { Button, buttonClasses } from "@/components/ui/button";
import { FieldError } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { useI18n } from "@/lib/i18n/client";
import type { MessageKey } from "@/lib/i18n/config";
import { songRef } from "@/lib/presentations";
import { cn } from "@/lib/utils";

function useDebounced(value: string, delay: number) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

type Props = {
  id: string;
  /** Names the song in buttons and lists ("Hiệp Lễ", "Hiệp Lễ – bài 2"). */
  label: string;
  /** The search box has no <label> of its own (a section with several songs): name it with label. */
  labelInput?: boolean;
  value: SongRef | null;
  onChange: (song: SongRef | null) => void;
  /** A message key from the server, e.g. errors.songRequired. */
  error?: MessageKey;
  disabled?: boolean;
};

/**
 * Chooses one song of the library by title, location code (NL-1.03), composer or first
 * sentence, with the existing search (accents optional). A song without presentation data can
 * be chosen; it then shows what is missing, and for admins where to add it.
 */
export function SongPicker({ id, label, labelInput, value, onChange, error, disabled }: Props) {
  const { t } = useI18n();
  const inputRef = useRef<HTMLInputElement>(null);
  const listId = useId();
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const query = useDebounced(text.trim(), 250);
  const results = useSongs({ q: query, sort: "relevance", pageSize: 8 }, { enabled: open && query.length > 0 });
  const items = query.length > 0 ? (results.data?.items ?? []) : [];
  // The chosen song as it is now: lyrics added in another tab show when the window gets focus again.
  const chosen = useChosenSong(value?.id ?? null);
  const current = chosen.data && value && chosen.data.id === value.id ? { ...value, hasLyrics: chosen.data.hasLyrics } : value;

  function choose(song: SongListItem) {
    onChange(songRef(song));
    setText("");
    setOpen(false);
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) setOpen(true);
      if (items.length > 0) setActive((index) => (index + (event.key === "ArrowDown" ? 1 : items.length - 1)) % items.length);
    } else if (event.key === "Enter") {
      // Never submits the form: Enter picks the highlighted song.
      event.preventDefault();
      if (open && items[active]) choose(items[active]);
    } else if (event.key === "Escape") {
      if (open) {
        event.preventDefault();
        setOpen(false);
      } else if (text) {
        event.preventDefault();
        setText("");
      }
    }
  }

  if (current) {
    return (
      // Focused when the server reports a problem with this song (tabIndex -1: not in the tab order).
      <div
        id={id}
        role="group"
        aria-label={label}
        aria-describedby={error && error !== "errors.songHasNoLyrics" ? `${id}-error` : undefined}
        tabIndex={-1}
        className="space-y-2 rounded-lg focus-visible:ring-2 focus-visible:ring-brand-500/40 focus-visible:outline-none"
      >
        {/* Two groups that sit on one line when there is room, and on two lines on a phone. */}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-stone-300 bg-white px-3 py-2.5 shadow-sm">
          <div className="flex min-w-[min(100%,16rem)] flex-1 items-center gap-3">
            <LocationBadgeText location={current.location} />
            <div className="min-w-0 flex-1">
              <p className="font-semibold text-stone-900">
                <Link to={`/songs/${current.id}`} target="_blank" className="hover:text-brand-800 hover:underline">
                  {current.title}
                </Link>
              </p>
              {current.composer ? <p className="text-sm text-stone-600">{current.composer}</p> : null}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <PresentationStatus hasLyrics={current.hasLyrics} />
            <div className="flex gap-1">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  onChange(null);
                  window.setTimeout(() => inputRef.current?.focus(), 0);
                }}
                disabled={disabled}
                aria-label={`${t("songPicker.change")}: ${label}`}
              >
                {t("songPicker.change")}
              </Button>
              <button
                type="button"
                onClick={() => onChange(null)}
                disabled={disabled}
                className="inline-flex size-9 items-center justify-center rounded-lg text-stone-500 hover:bg-stone-100 hover:text-stone-800 disabled:opacity-50"
                aria-label={`${t("songPicker.clear")}: ${label}`}
                title={t("songPicker.clear")}
              >
                <X className="size-5" />
              </button>
            </div>
          </div>
        </div>
        {!current.hasLyrics ? (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5" aria-live="polite">
            <p className="min-w-0 flex-1 text-[15px] font-medium text-amber-900">{t("lyrics.none")}</p>
            <a
              href={`/songs/${current.id}/edit?import=1#lyrics`}
              target="_blank"
              rel="noopener"
              className={buttonClasses({ variant: "secondary", size: "sm" })}
            >
              <FileUp className="size-4" aria-hidden />
              {t("lyrics.import")}
              <span className="sr-only">{t("presentations.newTab")}</span>
            </a>
            <a
              href={`/songs/${current.id}/edit#lyrics`}
              target="_blank"
              rel="noopener"
              className={buttonClasses({ variant: "secondary", size: "sm" })}
            >
              <Pencil className="size-4" aria-hidden />
              {t("lyrics.edit")}
              <span className="sr-only">{t("presentations.newTab")}</span>
            </a>
          </div>
        ) : null}
        {/* "No presentation data" is the notice above (and no longer true once lyrics were added). */}
        {error && error !== "errors.songHasNoLyrics" ? <FieldError id={`${id}-error`}>{t(error)}</FieldError> : null}
      </div>
    );
  }

  const expanded = open && query.length > 0;
  return (
    <div className="space-y-1.5">
      <div className="relative">
        <Search className="pointer-events-none absolute top-1/2 left-3 size-5 -translate-y-1/2 text-stone-400" aria-hidden />
        <input
          ref={inputRef}
          id={id}
          type="text"
          role="combobox"
          aria-expanded={expanded}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-label={labelInput ? label : undefined}
          aria-activedescendant={expanded && items[active] ? `${listId}-${items[active].id}` : undefined}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-error` : undefined}
          value={text}
          onChange={(event) => {
            setText(event.target.value);
            setActive(0);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => setOpen(false)}
          onKeyDown={onKeyDown}
          placeholder={t("songPicker.placeholder")}
          autoComplete="off"
          spellCheck={false}
          maxLength={100}
          disabled={disabled}
          className={cn(
            "h-11 w-full rounded-lg border border-stone-300 bg-white pr-10 pl-10 text-base text-stone-900 shadow-sm placeholder:text-stone-400",
            "hover:border-stone-400 focus:border-brand-500 focus:ring-2 focus:ring-brand-500/25 focus:outline-none disabled:bg-stone-100",
            "aria-invalid:border-red-600 aria-invalid:ring-red-600/20",
          )}
        />
        {results.isFetching && expanded ? <Spinner className="absolute top-1/2 right-3 size-5 -translate-y-1/2 text-stone-400" /> : null}
        {expanded ? (
          <ul
            id={listId}
            role="listbox"
            aria-label={label}
            className="absolute inset-x-0 top-full z-20 mt-1 max-h-96 overflow-y-auto rounded-lg border border-stone-200 bg-white py-1 shadow-lg"
          >
            {items.map((song, index) => (
              <li
                key={song.id}
                id={`${listId}-${song.id}`}
                role="option"
                aria-selected={index === active}
                // Chosen on mouse down, before the input loses focus and closes the list.
                onMouseDown={(event) => {
                  event.preventDefault();
                  choose(song);
                }}
                onMouseEnter={() => setActive(index)}
                className={cn("flex cursor-pointer items-start gap-3 px-3 py-2", index === active ? "bg-brand-50" : "hover:bg-stone-50")}
              >
                <LocationBadge code={song.categoryCode} binder={song.binderNumber} page={song.pageNumber} size="sm" className="mt-0.5" />
                <div className="min-w-0 flex-1">
                  <p className="leading-snug font-medium text-stone-900">{song.title}</p>
                  {song.composer || song.firstSentence ? (
                    <p className="truncate text-sm text-stone-600">
                      {[song.composer, song.firstSentence ? `“${song.firstSentence}”` : null].filter(Boolean).join(" · ")}
                    </p>
                  ) : null}
                </div>
                <PresentationStatus hasLyrics={song.hasLyrics} className="mt-0.5 hidden sm:inline-flex" />
              </li>
            ))}
            {items.length === 0 ? (
              <li className="px-3 py-2 text-[15px] text-stone-600" role="presentation">
                {results.isFetching ? t("songPicker.searching") : t("songPicker.noResults")}
              </li>
            ) : null}
          </ul>
        ) : null}
      </div>
      {error ? <FieldError id={`${id}-error`}>{t(error)}</FieldError> : null}
    </div>
  );
}

/** The location of a chosen song (its code is all the weekly form knows: "NL-1.03"). */
function LocationBadgeText({ location }: { location: string }) {
  return (
    <span className="inline-flex items-center rounded-md bg-brand-800 px-2 py-0.5 font-mono text-[13px] font-semibold whitespace-nowrap text-white tabular shadow-sm">
      {location}
    </span>
  );
}
