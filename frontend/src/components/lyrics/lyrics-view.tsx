import type { SongLyrics } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { useI18n } from "@/lib/i18n/client";
import { CHORUS_ID, DEFAULT_CHORUS_LABEL } from "@/lib/lyrics";
import { cn } from "@/lib/utils";
import { blockName } from "./lyrics-editor";

/** A song's presentation lyrics, read-only: the singing order, then every part with its slides. */
export function LyricsView({ lyrics, sequence }: { lyrics: SongLyrics; sequence: string[] }) {
  const { t } = useI18n();
  const blocks = [...(lyrics.chorus ? [{ ...lyrics.chorus, id: CHORUS_ID }] : []), ...lyrics.verses];
  const byId = new Map(blocks.map((block) => [block.id, block]));
  const used = new Set(sequence);
  const labelOf = (id: string) => {
    if (id === CHORUS_ID) return lyrics.chorus?.label || DEFAULT_CHORUS_LABEL;
    const index = lyrics.verses.findIndex((verse) => verse.id === id);
    return index < 0 ? "?" : lyrics.verses[index].label || `#${index + 1}`;
  };
  const projected = sequence.reduce((sum, id) => sum + (byId.get(id)?.slides.length ?? 0), 0);

  return (
    <div className="space-y-6">
      <div>
        <h3 className="text-sm font-medium text-stone-500">{t("lyrics.sequence")}</h3>
        <ol className="mt-1.5 flex flex-wrap items-center gap-1.5">
          {sequence.map((id, index) => (
            <li
              key={index}
              className={cn(
                "rounded-md px-2 py-0.5 font-mono text-sm font-semibold ring-1 ring-inset",
                id === CHORUS_ID ? "bg-gold-50 text-gold-700 italic ring-gold-200" : "bg-brand-50 text-brand-800 ring-brand-200",
              )}
            >
              {labelOf(id)}
            </li>
          ))}
        </ol>
        <p className="mt-1.5 text-sm text-stone-600">{t("lyrics.projectedCount", { count: projected })}</p>
      </div>

      {blocks.map((block) => {
        const chorus = block.id === CHORUS_ID;
        return (
          <section key={block.id} aria-label={blockName(t, block)}>
            <h3 className="flex flex-wrap items-center gap-2 text-[15px] font-semibold text-stone-900">
              <span className={cn(chorus && "italic")}>{blockName(t, block)}</span>
              <span className="text-sm font-normal text-stone-500">· {t("lyrics.slideCount", { count: block.slides.length })}</span>
              {!used.has(block.id) ? <Badge tone="gold">{t("lyrics.notSung")}</Badge> : null}
            </h3>
            {/* The colours of the projected slides: white bold text on dark blue, choruses in italics. */}
            <ol className="mt-2 grid gap-2 sm:grid-cols-2">
              {block.slides.map((text, index) => (
                <li key={index} className="rounded-lg bg-[#002060] px-4 py-3 text-white shadow-sm">
                  <p className="text-xs font-medium text-white/60">{t("lyrics.slide", { n: index + 1 })}</p>
                  <p className={cn("mt-1 text-[15px] leading-snug font-semibold whitespace-pre-line", chorus && "italic")}>{text}</p>
                </li>
              ))}
            </ol>
          </section>
        );
      })}
    </div>
  );
}
