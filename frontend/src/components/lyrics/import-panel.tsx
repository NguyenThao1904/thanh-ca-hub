import { FileUp, TriangleAlert, Undo2 } from "lucide-react";
import type { ImportSegment, PresentationImport } from "@/api/types";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/lib/i18n/client";
import type { MessageKey, Translate } from "@/lib/i18n/config";
import { DEFAULT_CHORUS_LABEL } from "@/lib/lyrics";
import { warningText } from "@/lib/presentations";
import { cn } from "@/lib/utils";

const SECTION_KEYS: Record<string, MessageKey> = {
  nhap_le: "presentations.section.nhapLe",
  dang_le: "presentations.section.dangLe",
  hiep_le: "presentations.section.hiepLe",
  ket_le: "presentations.section.ketLe",
};

/** "Hiệp Lễ: ĐỂ CHÚA ĐẾN · slide 17–25". */
function segmentName(t: Translate, segment: ImportSegment) {
  const section = segment.section && SECTION_KEYS[segment.section] ? t(SECTION_KEYS[segment.section]) : null;
  const name = [section, segment.title].filter(Boolean).join(": ") || t("import.untitled");
  return t("import.segment", { name, from: segment.firstSlide, to: segment.lastSlide });
}

/** The part a slide was put in by the import ("ĐK", "1"), as proposed (before any correction). */
function proposedLabel(segment: ImportSegment, blockId: string) {
  if (blockId === "chorus") return segment.lyrics.chorus?.label || DEFAULT_CHORUS_LABEL;
  const index = segment.lyrics.verses.findIndex((verse) => verse.id === blockId);
  return index < 0 ? blockId : segment.lyrics.verses[index].label || `#${index + 1}`;
}

/**
 * What the import found: a notice that nothing is saved yet, the songs of a file that has
 * several (to pick the right one), what to check, and every slide of the original file.
 */
export function ImportPanel({
  result,
  segmentIndex,
  onChooseSegment,
  onDiscard,
  disabled,
}: {
  result: PresentationImport;
  segmentIndex: number;
  onChooseSegment: (index: number) => void;
  onDiscard: () => void;
  disabled: boolean;
}) {
  const { t } = useI18n();
  const segment = result.segments.find((item) => item.index === segmentIndex) ?? result.segments[0];
  const warnings = [...result.warnings, ...segment.warnings];

  return (
    <div className="rounded-xl border border-brand-200 bg-brand-50/60 p-4" role="status">
      <div className="flex flex-wrap items-start gap-3">
        <FileUp className="mt-0.5 size-5 shrink-0 text-brand-700" aria-hidden />
        <p className="min-w-0 flex-1 text-[15px] font-medium text-brand-900">{t("import.notice", { name: result.fileName })}</p>
        <Button variant="secondary" size="sm" onClick={onDiscard} disabled={disabled} icon={<Undo2 className="size-4" aria-hidden />}>
          {t("import.discard")}
        </Button>
      </div>

      {result.segments.length > 1 ? (
        <fieldset className="mt-4">
          <legend className="text-sm font-semibold text-stone-900">{t("import.segments")}</legend>
          <p className="text-sm text-stone-600">{t("import.segmentsHelp")}</p>
          <div className="mt-2 grid gap-1.5 sm:grid-cols-2">
            {result.segments.map((item) => (
              <label
                key={item.index}
                className={cn(
                  "flex cursor-pointer items-center gap-2.5 rounded-lg border bg-white px-3 py-2 text-[15px]",
                  item.index === segment.index ? "border-brand-500 ring-2 ring-brand-500/20" : "border-stone-200 hover:border-stone-300",
                )}
              >
                <input
                  type="radio"
                  name="import-segment"
                  className="size-4 accent-brand-800"
                  checked={item.index === segment.index}
                  onChange={() => onChooseSegment(item.index)}
                  disabled={disabled}
                />
                <span className="min-w-0">{segmentName(t, item)}</span>
              </label>
            ))}
          </div>
        </fieldset>
      ) : null}

      {warnings.length > 0 ? (
        <div className="mt-4">
          <p className="text-sm font-semibold text-amber-900">{t("import.warnings")}</p>
          <ul className="mt-1 space-y-1">
            {warnings.map((warning, index) => (
              <li key={index} className="flex items-start gap-1.5 text-sm text-amber-900">
                <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
                <span>{warningText(t, warning)}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <details className="group mt-4 rounded-lg border border-stone-200 bg-white">
        <summary className="cursor-pointer rounded-lg px-3 py-2.5 text-sm font-medium text-stone-800 hover:bg-stone-50">
          {t("import.sourceSlides", { from: segment.firstSlide, to: segment.lastSlide })}
        </summary>
        <ol className="max-h-[28rem] divide-y divide-stone-100 overflow-y-auto border-t border-stone-200">
          {segment.slides.map((slide) => (
            <li key={slide.number} className="grid grid-cols-[6.5rem_1fr] gap-3 px-3 py-2.5 text-sm">
              <div className="text-stone-500">
                <p className="font-medium text-stone-700">{t("lyrics.slide", { n: slide.number })}</p>
                <p className="font-mono text-xs">
                  {slide.role === "title"
                    ? t("import.sourceTitle")
                    : slide.blockId
                      ? t("import.sourceInto", { block: proposedLabel(segment, slide.blockId) })
                      : null}
                </p>
              </div>
              <p className={cn("whitespace-pre-line text-stone-800", slide.role === "title" && "text-stone-500 line-through")}>{slide.text}</p>
            </li>
          ))}
        </ol>
      </details>
    </div>
  );
}
