import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  ArrowDown,
  ArrowLeftRight,
  ArrowUp,
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  CornerLeftDown,
  CornerLeftUp,
  FileUp,
  GripVertical,
  Info,
  Plus,
  Trash2,
  TriangleAlert,
  WandSparkles,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode, type RefObject } from "react";
import { api, errorOf } from "@/api/client";
import type { LyricsFit, PresentationImport, SlideFit } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { FieldError, Input, Textarea } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { checkPptx, formatBytes, MAX_PPTX_BYTES, PPTX_ACCEPT } from "@/lib/files";
import { useI18n } from "@/lib/i18n/client";
import { localeTag, type Translate } from "@/lib/i18n/config";
import {
  addChorus,
  addSlide,
  addToSequence,
  addVerse,
  blockLabel,
  blocksOf,
  CHORUS_ID,
  DEFAULT_CHORUS_LABEL,
  draftFrom,
  draftInput,
  isEmptyDraft,
  makeChorus,
  makeVerse,
  moveInSequence,
  moveSlide,
  moveVerse,
  notInSequence,
  removeBlock,
  removeFromSequence,
  removeSlide,
  sequenceText,
  setLabel,
  setSequence,
  setSlideText,
  shiftKind,
  shiftSlide,
  startDraft,
  startsWithChorus,
  suggestedSequence,
  type DraftBlock,
  type LyricsDraft,
} from "@/lib/lyrics";
import { cn } from "@/lib/utils";
import { ImportPanel } from "./import-panel";

const SLIDE_TYPE = "application/x-thanhca-slide";
const SEQUENCE_TYPE = "application/x-thanhca-sequence";
const EMPTY_DRAFT: LyricsDraft = { chorus: null, verses: [], sequence: [] };

/** "Điệp khúc (ĐK)", "Lời 1", or "Lời không có nhãn". */
export function blockName(t: Translate, block: Pick<DraftBlock, "id" | "label">) {
  const label = block.label.trim();
  if (block.id === CHORUS_ID) return `${t("lyrics.chorus")} (${label || DEFAULT_CHORUS_LABEL})`;
  return label ? t("lyrics.verse", { label }) : t("lyrics.verseNoLabel");
}

function useDebounced<T>(value: T, delay: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

/** Font size and splitting of every slide, measured by the server with the generator's own rules. */
function useFitHints(title: string, draft: LyricsDraft) {
  const signature = JSON.stringify({ title: title.trim(), ...draftInput(draft) });
  const debounced = useDebounced(signature, 500);
  const hasText = blocksOf(draft).some((block) => block.slides.some((slide) => slide.text.trim()));
  const fit = useQuery({
    queryKey: ["presentation-fit", debounced],
    queryFn: ({ signal }) => api<LyricsFit>("/presentation-fit", { method: "POST", body: JSON.parse(debounced), signal }),
    enabled: hasText,
    placeholderData: keepPreviousData,
    staleTime: Infinity,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const hints = useMemo(() => new Map((fit.data?.slides ?? []).map((slide) => [`${slide.blockId}:${slide.index}`, slide])), [fit.data]);
  return { fit: fit.data, hints, updating: signature !== debounced || fit.isFetching };
}

type ImportState = { result: PresentationImport; segmentIndex: number; before: LyricsDraft };

type Props = {
  /** The song's title as typed in the form: shown in the heading of the first slide. */
  title: string;
  draft: LyricsDraft;
  onChange: (draft: LyricsDraft) => void;
  /** Messages per field ("verse_2.slides.0", "chorus.label", "presentationSequence", "lyrics"). */
  errors: Record<string, string>;
  onErrorsChange: (errors: Record<string, string>) => void;
  disabled?: boolean;
  /** The song has saved presentation data (so emptying the editor deletes it on save). */
  hasSaved: boolean;
  onUndoClear: () => void;
  /** Opened from "Nhập dữ liệu PowerPoint": put the focus on the import button. */
  focusImport?: boolean;
};

/** The "Lời trình chiếu" section of the song form. Nothing here is saved until the form is saved. */
export function LyricsEditor({ title, draft, onChange, errors, onErrorsChange, disabled = false, hasSaved, onUndoClear, focusImport }: Props) {
  const { t, locale } = useI18n();
  const fileInput = useRef<HTMLInputElement>(null);
  const importButton = useRef<HTMLButtonElement>(null);
  const pendingFocus = useRef<string | null>(null);
  const [imported, setImported] = useState<ImportState | null>(null);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<{ kind: "block"; block: DraftBlock } | { kind: "clear" } | null>(null);
  const { fit, hints, updating } = useFitHints(title, draft);

  useEffect(() => {
    if (focusImport) importButton.current?.focus();
  }, [focusImport]);

  const busy = disabled || importing;

  function update(next: LyricsDraft, clear: string[] | "all" = "all") {
    onChange(next);
    if (clear === "all") {
      if (Object.keys(errors).length > 0) onErrorsChange({});
    } else if (clear.some((key) => key in errors)) {
      const remaining = { ...errors };
      for (const key of clear) delete remaining[key];
      onErrorsChange(remaining);
    }
  }

  async function importFile(file: File) {
    setImportError(null);
    const problem = checkPptx(file);
    if (problem) {
      setImportError(
        problem.problem === "old"
          ? t("errors.pptxOldFormat", { name: file.name })
          : problem.problem === "size"
            ? t("errors.fileTooLarge", { name: file.name, size: formatBytes(MAX_PPTX_BYTES, localeTag(locale)) })
            : t("errors.pptxType", { name: file.name }),
      );
      return;
    }
    setImporting(true);
    try {
      const body = new FormData();
      body.append("file", file);
      if (title.trim()) body.append("title", title.trim());
      const result = await api<PresentationImport>("/presentation-import", { method: "POST", body });
      const segment = result.segments.find((item) => item.index === result.suggestedSegment) ?? result.segments[0];
      setImported({ result, segmentIndex: segment.index, before: imported?.before ?? draft });
      update(draftFrom(segment.lyrics, segment.presentationSequence));
    } catch (error) {
      const failure = errorOf(error);
      setImportError(t(failure.message, { ...failure.params, name: String(failure.params?.name || file.name) }));
    } finally {
      setImporting(false);
    }
  }

  function chooseSegment(index: number) {
    if (!imported) return;
    const segment = imported.result.segments.find((item) => item.index === index);
    if (!segment) return;
    setImported({ ...imported, segmentIndex: index });
    update(draftFrom(segment.lyrics, segment.presentationSequence));
  }

  function discardImport() {
    if (!imported) return;
    update(imported.before);
    setImported(null);
  }

  function addSlideTo(block: DraftBlock, after: string | null) {
    const result = addSlide(draft, block.key, after);
    pendingFocus.current = result.slideKey;
    update(result.draft);
  }

  function confirmRemove(block: DraftBlock) {
    if (block.slides.some((slide) => slide.text.trim())) setConfirm({ kind: "block", block });
    else update(removeBlock(draft, block.key));
  }

  // With no lyrics yet, the empty box below offers the import: the button at the top is shown
  // only when there is no such box (to import again over lyrics, or after clearing saved ones).
  const importInEmptyBox = isEmptyDraft(draft) && !hasSaved;
  const importHelp = t("lyricsEditor.importHelp", { size: formatBytes(MAX_PPTX_BYTES, localeTag(locale)) });

  function importButtonFor(variant: "primary" | "secondary") {
    return (
      <Button
        ref={importButton}
        variant={variant}
        size="sm"
        onClick={() => fileInput.current?.click()}
        disabled={busy}
        loading={importing}
        icon={<FileUp className="size-4" aria-hidden />}
      >
        {importing ? t("lyricsEditor.reading") : t("lyrics.import")}
      </Button>
    );
  }

  return (
    <div className="space-y-5">
      <input
        ref={fileInput}
        type="file"
        accept={PPTX_ACCEPT}
        className="hidden"
        tabIndex={-1}
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = "";
          if (file) void importFile(file);
        }}
      />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl text-sm text-stone-600">{t("lyricsEditor.help")}</p>
        {importInEmptyBox ? null : (
          <div className="flex flex-col items-end gap-1">
            {importButtonFor("secondary")}
            <p className="text-xs text-stone-500">{importHelp}</p>
          </div>
        )}
      </div>

      {importError ? (
        <div role="alert" className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-[15px] font-medium text-red-800">
          <TriangleAlert className="mt-0.5 size-5 shrink-0" aria-hidden />
          <span>{importError}</span>
        </div>
      ) : null}

      {imported ? (
        <ImportPanel
          result={imported.result}
          segmentIndex={imported.segmentIndex}
          onChooseSegment={chooseSegment}
          onDiscard={discardImport}
          disabled={busy}
        />
      ) : null}

      {errors.lyrics ? <FieldError>{errors.lyrics}</FieldError> : null}

      {isEmptyDraft(draft) ? (
        <div className="rounded-xl border border-dashed border-stone-300 bg-stone-50/60 px-5 py-8 text-center">
          <p className="text-base font-semibold text-stone-800">{t("lyricsEditor.empty")}</p>
          {hasSaved ? (
            <>
              <p className="mt-1 text-[15px] font-medium text-amber-800">{t("lyricsEditor.willBeCleared")}</p>
              <div className="mt-4 flex justify-center">
                <Button variant="secondary" size="sm" onClick={onUndoClear} disabled={busy}>
                  {t("form.undo")}
                </Button>
              </div>
            </>
          ) : (
            <>
              <p className="mt-1 text-[15px] text-stone-600">{t("lyricsEditor.emptyText")}</p>
              <div className="mt-4 flex flex-wrap justify-center gap-2">
                {importButtonFor("primary")}
                <Button variant="secondary" size="sm" onClick={() => update(startDraft())} disabled={busy}>
                  {t("lyricsEditor.typeIn")}
                </Button>
              </div>
              <p className="mt-3 text-xs text-stone-500">{importHelp}</p>
            </>
          )}
        </div>
      ) : (
        <>
          <SequenceEditor
            draft={draft}
            error={errors.presentationSequence}
            disabled={busy}
            onChange={(next) => update(next, ["presentationSequence", "lyrics"])}
          />

          {fit ? (
            <p className="text-xs text-stone-500">{t("lyricsEditor.fitHelp", { preferred: fit.preferredSize, minimum: fit.minimumSize })}</p>
          ) : null}

          <SlideBlocks
            draft={draft}
            errors={errors}
            hints={hints}
            preferredSize={fit?.preferredSize ?? null}
            hintsUpdating={updating}
            disabled={busy}
            pendingFocus={pendingFocus}
            onUpdate={update}
            onAddSlide={addSlideTo}
            onRemoveBlock={confirmRemove}
          />

          <div className="flex flex-wrap items-center gap-2">
            <Button variant="secondary" size="sm" onClick={() => update(addVerse(draft))} disabled={busy} icon={<Plus className="size-4" aria-hidden />}>
              {t("lyricsEditor.addVerse")}
            </Button>
            {!draft.chorus ? (
              <Button variant="secondary" size="sm" onClick={() => update(addChorus(draft))} disabled={busy} icon={<Plus className="size-4" aria-hidden />}>
                {t("lyricsEditor.addChorus")}
              </Button>
            ) : null}
            <Button
              variant="ghost"
              size="sm"
              className="ml-auto text-red-700 hover:bg-red-50 hover:text-red-800"
              onClick={() => setConfirm({ kind: "clear" })}
              disabled={busy}
              icon={<Trash2 className="size-4" aria-hidden />}
            >
              {t("lyricsEditor.clear")}
            </Button>
          </div>
        </>
      )}

      <ConfirmDialog
        open={confirm?.kind === "block"}
        onClose={() => setConfirm(null)}
        title={confirm?.kind === "block" ? t("lyricsEditor.removeBlockTitle", { name: blockName(t, confirm.block) }) : ""}
        confirmLabel={confirm?.kind === "block" ? t("lyricsEditor.removeBlock", { name: blockName(t, confirm.block) }) : ""}
        onConfirm={() => {
          if (confirm?.kind === "block") update(removeBlock(draft, confirm.block.key));
          setConfirm(null);
        }}
      >
        <p>{t("lyricsEditor.removeBlockText")}</p>
      </ConfirmDialog>

      <ConfirmDialog
        open={confirm?.kind === "clear"}
        onClose={() => setConfirm(null)}
        title={t("lyricsEditor.clearTitle")}
        confirmLabel={t("lyricsEditor.clear")}
        onConfirm={() => {
          setImported(null);
          update(EMPTY_DRAFT);
          setConfirm(null);
        }}
      >
        <p>{hasSaved ? t("lyricsEditor.clearText") : t("lyricsEditor.clearUnsavedText")}</p>
      </ConfirmDialog>
    </div>
  );
}

// --- The order ------------------------------------------------------------------------------

function SequenceEditor({
  draft,
  error,
  disabled,
  onChange,
}: {
  draft: LyricsDraft;
  error?: string;
  disabled: boolean;
  onChange: (draft: LyricsDraft) => void;
}) {
  const { t } = useI18n();
  const [dragged, setDragged] = useState<string | null>(null);
  const [dropAt, setDropAt] = useState<number | null>(null);
  const ids = draft.sequence.map((item) => item.blockId);
  const blocks = blocksOf(draft);
  const slideCount = (id: string) => blocks.find((block) => block.id === id)?.slides.length ?? 0;
  const projected = ids.reduce((sum, id) => sum + slideCount(id), 0);
  const missing = notInSequence(draft);

  const suggestions = (draft.chorus ? [startsWithChorus(draft), !startsWithChorus(draft)] : [false])
    .map((chorusFirst) => suggestedSequence(draft, chorusFirst))
    .filter((option, index, all) => option.length > 0 && option.join() !== ids.join() && all.findIndex((other) => other.join() === option.join()) === index);

  function onDragOver(event: DragEvent<HTMLLIElement>, index: number) {
    if (!dragged || !event.dataTransfer.types.includes(SEQUENCE_TYPE)) return;
    event.preventDefault();
    const rect = event.currentTarget.getBoundingClientRect();
    const position = event.clientX > rect.left + rect.width / 2 ? index + 1 : index;
    setDropAt((current) => (current === position ? current : position));
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    const from = draft.sequence.findIndex((item) => item.key === dragged);
    if (dragged && dropAt != null && from >= 0) onChange(moveInSequence(draft, dragged, dropAt > from ? dropAt - 1 : dropAt));
    setDragged(null);
    setDropAt(null);
  }

  return (
    <div className="rounded-xl border border-stone-200 bg-stone-50/70 p-4">
      <h3 className="text-[15px] font-semibold text-stone-900">{t("lyrics.sequence")}</h3>
      <p className="mt-0.5 text-sm text-stone-600">{t("lyricsEditor.sequenceHelp")}</p>

      {ids.length > 0 ? (
        <ol className="mt-3 flex flex-wrap items-center gap-2" aria-label={t("lyrics.sequence")}>
          {draft.sequence.map((item, index) => {
            const label = blockLabel(draft, item.blockId);
            const chorus = item.blockId === CHORUS_ID;
            return (
              <li
                key={item.key}
                draggable={!disabled}
                onDragStart={(event) => {
                  event.dataTransfer.setData(SEQUENCE_TYPE, item.key);
                  event.dataTransfer.effectAllowed = "move";
                  setDragged(item.key);
                }}
                onDragEnd={() => {
                  setDragged(null);
                  setDropAt(null);
                }}
                onDragOver={(event) => onDragOver(event, index)}
                onDrop={onDrop}
                title={t("lyricsEditor.dragChip")}
                className={cn(
                  "relative flex h-9 cursor-grab items-center rounded-lg pl-2.5 ring-1 ring-inset active:cursor-grabbing",
                  chorus ? "bg-gold-50 text-gold-700 ring-gold-200" : "bg-white text-brand-800 ring-brand-200",
                  dragged === item.key && "opacity-40",
                  dropAt === index && dragged && "before:absolute before:inset-y-0 before:-left-1.5 before:w-0.5 before:rounded before:bg-brand-500",
                  dropAt === index + 1 &&
                    dragged &&
                    index === ids.length - 1 &&
                    "after:absolute after:inset-y-0 after:-right-1.5 after:w-0.5 after:rounded after:bg-brand-500",
                )}
              >
                <span className="mr-1 text-xs text-stone-400 tabular" aria-hidden>
                  {index + 1}.
                </span>
                <span className={cn("mr-1 font-mono text-sm font-semibold", chorus && "italic")}>{label}</span>
                <ChipButton
                  label={t("lyricsEditor.moveEarlier", { label, n: index + 1 })}
                  disabled={disabled || index === 0}
                  onClick={() => onChange(moveInSequence(draft, item.key, index - 1))}
                >
                  <ChevronLeft className="size-4" />
                </ChipButton>
                <ChipButton
                  label={t("lyricsEditor.moveLater", { label, n: index + 1 })}
                  disabled={disabled || index === ids.length - 1}
                  onClick={() => onChange(moveInSequence(draft, item.key, index + 1))}
                >
                  <ChevronRight className="size-4" />
                </ChipButton>
                <ChipButton
                  label={t("lyricsEditor.removeFromSequence", { label, n: index + 1 })}
                  disabled={disabled}
                  onClick={() => onChange(removeFromSequence(draft, item.key))}
                >
                  <X className="size-4" />
                </ChipButton>
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="mt-3 text-sm text-stone-600">{t("lyricsEditor.sequenceEmpty")}</p>
      )}

      {error ? (
        <div className="mt-2">
          <FieldError>{error}</FieldError>
        </div>
      ) : null}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <span className="text-sm text-stone-600">{t("lyricsEditor.addToSequence")}</span>
        {blocks.map((block) => {
          const label = blockLabel(draft, block.id);
          return (
            <Button
              key={block.key}
              variant="secondary"
              size="sm"
              className="h-8 px-2.5 font-mono"
              onClick={() => onChange(addToSequence(draft, block.id))}
              disabled={disabled}
              aria-label={t("lyricsEditor.addToSequenceLabel", { label })}
            >
              + {label}
            </Button>
          );
        })}
      </div>

      {suggestions.length > 0 ? (
        <div className="mt-2 flex flex-wrap gap-2">
          {suggestions.map((option) => (
            <Button
              key={option.join()}
              variant="subtle"
              size="sm"
              onClick={() => onChange(setSequence(draft, option))}
              disabled={disabled}
              icon={<WandSparkles className="size-4" aria-hidden />}
            >
              {t("lyricsEditor.suggest", { order: sequenceText(draft, option) })}
            </Button>
          ))}
        </div>
      ) : null}

      {missing.length > 0 ? (
        <p className="mt-3 flex items-start gap-1.5 text-sm font-medium text-amber-800">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          {t("lyricsEditor.notInSequence", { labels: missing.map((block) => blockName(t, block)).join(", ") })}
        </p>
      ) : null}
      {projected > 0 ? <p className="mt-2 text-sm text-stone-600">{t("lyrics.projectedCount", { count: projected })}</p> : null}
    </div>
  );
}

function ChipButton({ label, disabled, onClick, children }: { label: string; disabled: boolean; onClick: () => void; children: ReactNode }) {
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

// --- Verses, chorus and their slides --------------------------------------------------------

type DropTarget = { blockKey: string; before: string | null };

function SlideBlocks({
  draft,
  errors,
  hints,
  preferredSize,
  hintsUpdating,
  disabled,
  pendingFocus,
  onUpdate,
  onAddSlide,
  onRemoveBlock,
}: {
  draft: LyricsDraft;
  errors: Record<string, string>;
  hints: Map<string, SlideFit>;
  preferredSize: number | null;
  hintsUpdating: boolean;
  disabled: boolean;
  pendingFocus: RefObject<string | null>;
  onUpdate: (draft: LyricsDraft, clear?: string[] | "all") => void;
  onAddSlide: (block: DraftBlock, after: string | null) => void;
  onRemoveBlock: (block: DraftBlock) => void;
}) {
  const { t } = useI18n();
  // A slide becomes draggable only while its handle is pressed, so text in it can still be selected.
  const [armed, setArmed] = useState<string | null>(null);
  const [dragged, setDragged] = useState<string | null>(null);
  const [target, setTarget] = useState<DropTarget | null>(null);
  const blocks = blocksOf(draft);

  function over(event: DragEvent, next: DropTarget) {
    if (!dragged || !event.dataTransfer.types.includes(SLIDE_TYPE)) return;
    event.preventDefault();
    event.stopPropagation();
    setTarget((current) => (current?.blockKey === next.blockKey && current.before === next.before ? current : next));
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    event.stopPropagation();
    if (dragged && target) onUpdate(moveSlide(draft, dragged, target.blockKey, target.before));
    endDrag();
  }

  function endDrag() {
    setDragged(null);
    setTarget(null);
    setArmed(null);
  }

  return (
    <div className="space-y-4">
      {blocks.map((block, blockIndex) => {
        const chorus = block.id === CHORUS_ID;
        const name = blockName(t, block);
        const verseIndex = chorus ? -1 : draft.verses.indexOf(block);
        const inSequence = draft.sequence.some((item) => item.blockId === block.id);
        const labelId = `lyrics-${block.key}-label`;
        const labelError = errors[`${block.id}.label`];
        return (
          <section
            key={block.key}
            aria-label={name}
            className={cn("rounded-xl border bg-white shadow-sm", chorus ? "border-gold-200" : "border-stone-200")}
          >
            <header
              className={cn(
                "flex flex-wrap items-center gap-x-3 gap-y-2 rounded-t-xl border-b px-4 py-3",
                chorus ? "border-gold-200 bg-gold-50/70" : "border-stone-200 bg-stone-50/70",
              )}
            >
              <h3 className={cn("text-[15px] font-semibold text-stone-900", chorus && "italic")}>{name}</h3>
              {!inSequence ? <Badge tone="gold">{t("lyrics.notSung")}</Badge> : null}
              <div className="flex items-center gap-2">
                <label htmlFor={labelId} className="text-sm text-stone-600">
                  {t("lyricsEditor.label")}
                </label>
                <Input
                  id={labelId}
                  value={block.label}
                  onChange={(event) => onUpdate(setLabel(draft, block.key, event.target.value), [`${block.id}.label`])}
                  maxLength={20}
                  disabled={disabled}
                  title={t("lyricsEditor.labelHelp")}
                  aria-invalid={labelError ? true : undefined}
                  aria-describedby={labelError ? `${labelId}-error` : undefined}
                  className="h-9 w-20 px-2 font-mono text-sm"
                />
              </div>
              <div className="ml-auto flex flex-wrap items-center gap-1">
                {!chorus ? (
                  <>
                    <IconButton
                      label={t("lyricsEditor.moveVerseUp", { name })}
                      disabled={disabled || verseIndex <= 0}
                      onClick={() => onUpdate(moveVerse(draft, block.key, -1), [])}
                    >
                      <ArrowUp className="size-4" />
                    </IconButton>
                    <IconButton
                      label={t("lyricsEditor.moveVerseDown", { name })}
                      disabled={disabled || verseIndex === draft.verses.length - 1}
                      onClick={() => onUpdate(moveVerse(draft, block.key, 1), [])}
                    >
                      <ArrowDown className="size-4" />
                    </IconButton>
                  </>
                ) : null}
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => onUpdate(chorus ? makeVerse(draft) : makeChorus(draft, block.key))}
                  disabled={disabled}
                  title={chorus ? undefined : t("lyricsEditor.makeChorusHelp")}
                  icon={<ArrowLeftRight className="size-4" aria-hidden />}
                >
                  {chorus ? t("lyricsEditor.makeVerse") : t("lyricsEditor.makeChorus")}
                </Button>
                <IconButton label={t("lyricsEditor.removeBlock", { name })} disabled={disabled} onClick={() => onRemoveBlock(block)} danger>
                  <Trash2 className="size-4" />
                </IconButton>
              </div>
              {labelError ? (
                <div className="basis-full">
                  <FieldError id={`${labelId}-error`}>{labelError}</FieldError>
                </div>
              ) : null}
            </header>

            <div className="space-y-3 p-4">
              {errors[block.id] ? <FieldError>{errors[block.id]}</FieldError> : null}
              {block.slides.length === 0 ? <p className="text-sm text-stone-600">{t("lyricsEditor.noSlides")}</p> : null}
              <ol className="space-y-3">
                {block.slides.map((slide, index) => {
                  const number = index + 1;
                  const fieldId = `lyrics-${slide.key}`;
                  const error = errors[`${block.id}.slides.${index}`];
                  const hint = slide.text.trim() ? hints.get(`${block.id}:${index}`) : undefined;
                  const up = shiftKind(draft, slide.key, -1);
                  const down = shiftKind(draft, slide.key, 1);
                  const nextKey = block.slides[index + 1]?.key ?? null;
                  return (
                    <li
                      key={slide.key}
                      draggable={!disabled && armed === slide.key}
                      onDragStart={(event) => {
                        event.dataTransfer.setData(SLIDE_TYPE, slide.key);
                        event.dataTransfer.effectAllowed = "move";
                        setDragged(slide.key);
                      }}
                      onDragEnd={endDrag}
                      onDragOver={(event) => {
                        const rect = event.currentTarget.getBoundingClientRect();
                        const after = event.clientY > rect.top + rect.height / 2;
                        over(event, { blockKey: block.key, before: after ? nextKey : slide.key });
                      }}
                      onDrop={drop}
                      className={cn(
                        "relative rounded-lg border border-stone-200 bg-white p-3",
                        dragged === slide.key && "opacity-40",
                        target?.blockKey === block.key &&
                          target.before === slide.key &&
                          "before:absolute before:inset-x-0 before:-top-2 before:h-0.5 before:rounded before:bg-brand-500",
                      )}
                    >
                      <div className="mb-2 flex items-center gap-1">
                        <span
                          className="-ml-1 inline-flex size-8 cursor-grab items-center justify-center rounded-md text-stone-400 hover:bg-stone-100 hover:text-stone-700 active:cursor-grabbing"
                          onPointerDown={() => setArmed(slide.key)}
                          onPointerUp={() => setArmed(null)}
                          title={t("lyricsEditor.drag", { n: number })}
                          aria-hidden
                        >
                          <GripVertical className="size-4" />
                        </span>
                        <label htmlFor={fieldId} className="text-sm font-medium text-stone-700">
                          {t("lyrics.slide", { n: number })}
                        </label>
                        <div className="ml-auto flex items-center gap-0.5">
                          <IconButton
                            label={
                              up === "across"
                                ? t("lyricsEditor.moveToAbove", { n: number, block: blockName(t, blocks[blockIndex - 1]) })
                                : t("lyricsEditor.moveUp", { n: number })
                            }
                            disabled={disabled || up === null}
                            onClick={() => onUpdate(shiftSlide(draft, slide.key, -1))}
                          >
                            {up === "across" ? <CornerLeftUp className="size-4" /> : <ArrowUp className="size-4" />}
                          </IconButton>
                          <IconButton
                            label={
                              down === "across"
                                ? t("lyricsEditor.moveToBelow", { n: number, block: blockName(t, blocks[blockIndex + 1]) })
                                : t("lyricsEditor.moveDown", { n: number })
                            }
                            disabled={disabled || down === null}
                            onClick={() => onUpdate(shiftSlide(draft, slide.key, 1))}
                          >
                            {down === "across" ? <CornerLeftDown className="size-4" /> : <ArrowDown className="size-4" />}
                          </IconButton>
                          <IconButton label={t("lyricsEditor.addSlideBelow", { n: number })} disabled={disabled} onClick={() => onAddSlide(block, slide.key)}>
                            <Plus className="size-4" />
                          </IconButton>
                          <IconButton
                            label={t("lyricsEditor.removeSlide", { n: number })}
                            disabled={disabled}
                            onClick={() => onUpdate(removeSlide(draft, block.key, slide.key))}
                            danger
                          >
                            <Trash2 className="size-4" />
                          </IconButton>
                        </div>
                      </div>
                      <Textarea
                        id={fieldId}
                        ref={(node) => {
                          if (node && pendingFocus.current === slide.key) {
                            pendingFocus.current = null;
                            node.focus();
                          }
                        }}
                        value={slide.text}
                        onChange={(event) =>
                          onUpdate(setSlideText(draft, block.key, slide.key, event.target.value), [`${block.id}.slides.${index}`, block.id])
                        }
                        rows={Math.max(3, slide.text.split("\n").length + 1)}
                        disabled={disabled}
                        aria-invalid={error ? true : undefined}
                        aria-describedby={[error ? `${fieldId}-error` : null, hint ? `${fieldId}-hint` : null].filter(Boolean).join(" ") || undefined}
                        className={cn("min-h-0 resize-y text-[16px] font-medium", chorus && "italic")}
                      />
                      {error ? (
                        <div className="mt-1.5">
                          <FieldError id={`${fieldId}-error`}>{error}</FieldError>
                        </div>
                      ) : null}
                      {hint && preferredSize != null ? (
                        <FitHint id={`${fieldId}-hint`} hint={hint} preferredSize={preferredSize} updating={hintsUpdating} />
                      ) : null}
                    </li>
                  );
                })}
              </ol>
              <div
                onDragOver={(event) => over(event, { blockKey: block.key, before: null })}
                onDrop={drop}
                className={cn(
                  "relative rounded-lg",
                  target?.blockKey === block.key &&
                    target.before === null &&
                    "before:absolute before:inset-x-0 before:-top-2 before:h-0.5 before:rounded before:bg-brand-500",
                )}
              >
                <Button variant="ghost" size="sm" onClick={() => onAddSlide(block, null)} disabled={disabled} icon={<Plus className="size-4" aria-hidden />}>
                  {t("lyricsEditor.addSlide")}
                </Button>
              </div>
            </div>
          </section>
        );
      })}
    </div>
  );
}

function FitHint({ id, hint, preferredSize, updating }: { id: string; hint: SlideFit; preferredSize: number; updating: boolean }) {
  const { t } = useI18n();
  const split = hint.parts > 1;
  const smaller = !split && hint.size < preferredSize;
  return (
    <p
      id={id}
      className={cn(
        "mt-1.5 flex items-center gap-1.5 text-xs font-medium transition-opacity",
        split ? "text-amber-800" : smaller ? "text-stone-600" : "text-emerald-700",
        updating && "opacity-50",
      )}
    >
      {split ? (
        <TriangleAlert className="size-3.5 shrink-0" aria-hidden />
      ) : smaller ? (
        <Info className="size-3.5 shrink-0" aria-hidden />
      ) : (
        <CircleCheck className="size-3.5 shrink-0" aria-hidden />
      )}
      {split
        ? t("lyricsEditor.fitSplit", { parts: hint.parts })
        : smaller
          ? t("lyricsEditor.fitSmaller", { size: hint.size })
          : t("lyricsEditor.fitOk", { size: hint.size })}
      {updating ? <Spinner className="size-3" /> : null}
    </p>
  );
}

function IconButton({
  label,
  disabled,
  onClick,
  danger,
  children,
}: {
  label: string;
  disabled?: boolean;
  onClick: () => void;
  danger?: boolean;
  children: ReactNode;
}) {
  return (
    <button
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
