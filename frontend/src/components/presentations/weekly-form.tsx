import { useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Download, FileText, FileX, Plus, RotateCcw, Trash2, TriangleAlert } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { api, errorOf, type ActionError } from "@/api/client";
import { keys } from "@/api/queries";
import type { Generation, PresentationType, SongRef, SongSection, WeeklyPresentation } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Field, FieldError, FormAlert, Input, Textarea } from "@/components/ui/field";
import { IconButton } from "@/components/ui/icon-button";
import { LeaveDialog, useLeaveGuard } from "@/components/ui/leave-guard";
import { formatBytes } from "@/lib/files";
import { formatDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n/client";
import { localeTag, type MessageKey } from "@/lib/i18n/config";
import {
  deckSettingsFrom,
  DEFAULT_FILE_NAMES,
  emptyValues,
  fieldElementId,
  fieldOrder,
  fileUrl,
  generateInput,
  hasInput,
  isSongSection,
  latestFiles,
  MAX_FILE_NAME_LENGTH,
  MAX_SONGS,
  moveItem,
  PRESENTATION_TYPES,
  sameInput,
  settingsChanged,
  settingsOf,
  songField,
  songSlot,
  valuesFrom,
  WEEKLY_ROWS,
  warningText,
  withType,
  type DeckSettings,
  type SongSlot,
  type WeeklyRow,
  type WeeklyValues,
} from "@/lib/presentations";
import { cn } from "@/lib/utils";
import { CoverPicker } from "./cover-picker";
import { SongPicker } from "./song-picker";

/** "form": the Tạo PowerPoint button; a number: the file being made again. */
type Pending = "form" | number | null;

function focusLater(id: string) {
  window.setTimeout(() => document.getElementById(id)?.focus(), 0);
}

/**
 * The week's input, always in the order of the Mass, then the deck to make: Thứ Năm or Chúa Nhật,
 * its file name and first-slide picture. "Tạo PowerPoint" saves the input (the first time, as a
 * new week) and builds that one deck on the server.
 */
export function WeeklyForm({ presentation }: { presentation: WeeklyPresentation | null }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [values, setValues] = useState<WeeklyValues>(() => (presentation ? valuesFrom(presentation) : emptyValues()));
  const [errors, setErrors] = useState<Record<string, MessageKey>>({});
  const [formError, setFormError] = useState<ActionError | null>(null);
  const [settings, setSettings] = useState<DeckSettings>(() => deckSettingsFrom(presentation));
  const [uploading, setUploading] = useState(false);
  const [pending, setPending] = useState<Pending>(null);
  const [deleting, setDeleting] = useState<"confirm" | "deleting" | null>(null);
  const busy = pending !== null || deleting === "deleting";
  // The field to focus after a refused request, once the form is enabled again (a disabled field
  // cannot take the focus).
  const focusAfterRequest = useRef<string | null>(null);
  useEffect(() => {
    if (busy || !focusAfterRequest.current) return;
    document.getElementById(focusAfterRequest.current)?.focus();
    focusAfterRequest.current = null;
  });

  const changed = presentation ? !sameInput(values, presentation) : hasInput(values);
  // A picture uploaded or a name typed but not used yet is also lost when leaving.
  const { blocker, allowLeave } = useLeaveGuard(changed || settingsChanged(settings, deckSettingsFrom(presentation)));

  function clearError(field: string) {
    setErrors((current) => {
      if (!(field in current)) return current;
      const next = { ...current };
      delete next[field];
      return next;
    });
  }

  function setSong(section: SongSection, index: number, song: SongRef | null) {
    setValues((current) => ({
      ...current,
      songs: { ...current.songs, [section]: current.songs[section].map((slot, at) => (at === index ? { ...slot, song } : slot)) },
    }));
    clearError(songField(section, index));
  }

  function setSlots(section: SongSection, slots: SongSlot[]) {
    setValues((current) => ({ ...current, songs: { ...current.songs, [section]: slots } }));
    // The places of the section changed: messages about them may no longer match their position.
    setErrors((current) =>
      Object.fromEntries(Object.entries(current).filter(([field]) => field !== section && !field.startsWith(`${section}.`))),
    );
  }

  function addSong(section: SongSection) {
    const slots = values.songs[section];
    if (slots.length >= MAX_SONGS[section]) return;
    setSlots(section, [...slots, songSlot()]);
    focusLater(fieldElementId(songField(section, slots.length)));
  }

  function removeSong(section: SongSection, index: number) {
    setSlots(section, values.songs[section].filter((_, at) => at !== index));
    focusLater(`${fieldElementId(section)}-add`);
  }

  function moveSong(section: SongSection, index: number, to: number) {
    const slots = values.songs[section];
    setSlots(section, moveItem(slots, index, to));
    // The same button in the new place, or the other one once the song has reached the end.
    const direction = to < index ? "up" : "down";
    const blocked = direction === "up" ? to === 0 : to === slots.length - 1;
    focusLater(`${fieldElementId(songField(section, to))}-${blocked ? (direction === "up" ? "down" : "up") : direction}`);
  }

  function setText(field: "dapCaTitle" | "dapCaText" | "alleluiaText", value: string) {
    setValues((current) => ({ ...current, [field]: value }));
    clearError(field);
  }

  function setType(type: PresentationType) {
    setSettings((current) => withType(current, type));
    clearError("presentationType");
    clearError("fileName");
  }

  function setFileName(fileName: string) {
    setSettings((current) => ({ ...current, fileName }));
    clearError("fileName");
  }

  function setCover(coverImageId: number | null) {
    setSettings((current) => ({ ...current, coverImageId }));
    clearError("coverImageId");
  }

  /** Builds one deck: the one set up in the form, or a failed file again with its own settings. */
  async function generate(deck: DeckSettings, which: Exclude<Pending, null>) {
    if (busy || uploading) return;
    setPending(which);
    setFormError(null);
    setErrors({});
    try {
      const body = generateInput(values, deck, presentation?.id ?? null);
      const result = await api<WeeklyPresentation>("/presentations/generate", { method: "POST", body });
      queryClient.setQueryData(keys.presentation(result.id), result);
      void queryClient.invalidateQueries({ queryKey: ["presentation-history"] });
      void queryClient.invalidateQueries({ queryKey: ["activity"] });
      if (result.generations[0]?.status === "failed") toast.error(t("presentations.failed"));
      else toast.success(t("presentations.created", { name: result.generations[0]?.fileName ?? "" }));
      if (presentation?.id !== result.id) {
        // The new week now has an address: /presentations/<id>.
        allowLeave();
        navigate(`/presentations/${result.id}`, { replace: true });
      }
    } catch (error) {
      const failure = errorOf(error);
      setFormError(failure);
      setErrors(failure.fieldErrors ?? {});
      const first = fieldOrder(values).find((field) => failure.fieldErrors?.[field]);
      if (first) focusAfterRequest.current = fieldElementId(first);
    } finally {
      setPending(null);
    }
  }

  async function deleteWeek() {
    if (!presentation) return;
    setDeleting("deleting");
    try {
      await api(`/presentations/${presentation.id}`, { method: "DELETE" });
      toast.success(t("presentations.deleted"));
      void queryClient.invalidateQueries({ queryKey: ["presentation-history"] });
      void queryClient.invalidateQueries({ queryKey: ["activity"] });
      allowLeave();
      navigate("/presentations", { replace: true });
      queryClient.removeQueries({ queryKey: keys.presentation(presentation.id) });
    } catch (error) {
      toast.error(t(errorOf(error).message));
      setDeleting(null);
    }
  }

  function songRow(section: SongSection) {
    const heading = t(`presentations.section.${section}`);
    const slots = values.songs[section];
    const several = slots.length > 1;
    const max = MAX_SONGS[section];

    const places = slots.map((slot, index) => {
      const field = songField(section, index);
      const id = fieldElementId(field);
      const label = several ? t("presentations.songNumber", { section: heading, n: index + 1 }) : heading;
      const picker = (
        <SongPicker
          id={id}
          label={label}
          labelInput={several}
          value={slot.song}
          onChange={(song) => setSong(section, index, song)}
          error={errors[field]}
          disabled={busy}
        />
      );
      if (!several) return <div key={slot.key}>{picker}</div>;
      return (
        <li key={slot.key} className="flex items-start gap-1.5 sm:gap-2">
          <span aria-hidden className="mt-2.5 w-5 shrink-0 text-right text-[15px] font-semibold text-stone-500 tabular-nums">
            {index + 1}.
          </span>
          <div className="min-w-0 flex-1">{picker}</div>
          <div className="flex shrink-0 flex-col pt-0.5 sm:flex-row sm:pt-1">
            <IconButton
              id={`${id}-up`}
              label={t("presentations.moveSongUp", { name: label })}
              disabled={busy || index === 0}
              onClick={() => moveSong(section, index, index - 1)}
            >
              <ArrowUp className="size-4" />
            </IconButton>
            <IconButton
              id={`${id}-down`}
              label={t("presentations.moveSongDown", { name: label })}
              disabled={busy || index === slots.length - 1}
              onClick={() => moveSong(section, index, index + 1)}
            >
              <ArrowDown className="size-4" />
            </IconButton>
            <IconButton label={t("presentations.removeSong", { name: label })} danger disabled={busy} onClick={() => removeSong(section, index)}>
              <Trash2 className="size-4" />
            </IconButton>
          </div>
        </li>
      );
    });

    return (
      // With one place, the heading labels its search box; a chosen song is a group named after the row.
      <Row key={section} heading={heading} htmlFor={!several && !slots[0]?.song ? fieldElementId(section) : undefined}>
        <div className="space-y-3">
          {several ? <ol className="space-y-3">{places}</ol> : places}
          {several ? <p className="text-sm text-stone-600">{t("presentations.songsOrder")}</p> : null}
          {max > 1 ? (
            slots.length < max ? (
              <Button
                id={`${fieldElementId(section)}-add`}
                variant="secondary"
                size="sm"
                onClick={() => addSong(section)}
                disabled={busy}
                icon={<Plus className="size-4" aria-hidden />}
              >
                {t("presentations.addSong")}
              </Button>
            ) : (
              <p className="text-sm text-stone-600">
                {t("presentations.maxSongs", { max })}
              </p>
            )
          ) : null}
        </div>
      </Row>
    );
  }

  function row(name: WeeklyRow) {
    const heading = t(`presentations.section.${name}`);
    if (isSongSection(name)) return songRow(name);
    if (name === "dapCa") {
      return (
        <Row key={name} heading={heading}>
          <div className="grid gap-4">
            <Field
              id="weekly-dapCaTitle"
              label={t("presentations.dapCaTitle")}
              optionalText={t("form.optional")}
              hint={t("presentations.dapCaTitleHelp")}
              error={errors.dapCaTitle ? t(errors.dapCaTitle) : null}
            >
              {(control) => (
                <Input
                  {...control}
                  value={values.dapCaTitle}
                  onChange={(event) => setText("dapCaTitle", event.target.value)}
                  maxLength={200}
                  disabled={busy}
                  className="sm:max-w-xs"
                />
              )}
            </Field>
            <Field
              id="weekly-dapCaText"
              label={t("presentations.dapCaText")}
              required
              hint={t("presentations.textHelp")}
              error={errors.dapCaText ? t(errors.dapCaText) : null}
            >
              {(control) => (
                <Textarea
                  {...control}
                  value={values.dapCaText}
                  onChange={(event) => setText("dapCaText", event.target.value)}
                  rows={Math.max(3, values.dapCaText.split("\n").length + 1)}
                  maxLength={3000}
                  disabled={busy}
                  className="min-h-0 font-medium"
                />
              )}
            </Field>
          </div>
        </Row>
      );
    }
    return (
      <Row key={name} heading={heading}>
        <Field
          id="weekly-alleluiaText"
          label={t("presentations.alleluiaText")}
          required
          hint={t("presentations.textHelp")}
          error={errors.alleluiaText ? t(errors.alleluiaText) : null}
        >
          {(control) => (
            <Textarea
              {...control}
              value={values.alleluiaText}
              onChange={(event) => setText("alleluiaText", event.target.value)}
              rows={Math.max(3, values.alleluiaText.split("\n").length + 1)}
              maxLength={3000}
              disabled={busy}
              className="min-h-0 font-medium"
            />
          )}
        </Field>
      </Row>
    );
  }

  const files = presentation ? latestFiles(presentation) : [];

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader
          title={t("presentations.form")}
          actions={
            presentation ? (
              <Button
                variant="ghost"
                size="sm"
                className="text-red-700 hover:bg-red-50 hover:text-red-800"
                onClick={() => setDeleting("confirm")}
                disabled={busy}
                icon={<Trash2 className="size-4" aria-hidden />}
              >
                {t("common.delete")}
              </Button>
            ) : null
          }
        />
        <div className="divide-y divide-stone-100">{WEEKLY_ROWS.map(row)}</div>
        <div className="border-t border-stone-200 bg-stone-50/70">
          <h3 className="px-5 pt-4 text-sm font-semibold tracking-wide text-stone-600 uppercase">{t("presentations.deck")}</h3>
          <div className="divide-y divide-stone-100">
          <Row heading={t("presentations.deckType")} headingId="weekly-presentationType-label">
            <div role="radiogroup" aria-labelledby="weekly-presentationType-label" className="grid gap-2 sm:max-w-xl sm:grid-cols-2">
              {PRESENTATION_TYPES.map((type, index) => (
                <label
                  key={type}
                  className={cn(
                    "flex cursor-pointer items-start gap-2.5 rounded-lg border bg-white px-3 py-2.5",
                    settings.type === type ? "border-brand-500 ring-2 ring-brand-500/20" : "border-stone-200 hover:border-stone-300",
                    busy && "cursor-not-allowed opacity-70",
                  )}
                >
                  <input
                    id={index === 0 ? fieldElementId("presentationType") : undefined}
                    type="radio"
                    name="weekly-presentationType"
                    className="mt-1 size-4 accent-brand-800"
                    checked={settings.type === type}
                    onChange={() => setType(type)}
                    disabled={busy}
                  />
                  <span className="min-w-0">
                    <span className="block text-[15px] font-semibold text-stone-900">{t(`presentations.type.${type}`)}</span>
                    <span className="block text-sm text-stone-600">{t(`presentations.typeHelp.${type}`)}</span>
                  </span>
                </label>
              ))}
            </div>
            {errors.presentationType ? <FieldError>{t(errors.presentationType)}</FieldError> : null}
          </Row>
          <Row heading={t("presentations.fileName")} htmlFor={fieldElementId("fileName")}>
            <div className="space-y-1.5">
              <div className="flex sm:max-w-sm">
                <Input
                  id={fieldElementId("fileName")}
                  value={settings.fileName}
                  onChange={(event) => setFileName(event.target.value)}
                  placeholder={DEFAULT_FILE_NAMES[settings.type]}
                  maxLength={MAX_FILE_NAME_LENGTH}
                  disabled={busy}
                  autoComplete="off"
                  spellCheck={false}
                  aria-invalid={errors.fileName ? true : undefined}
                  aria-describedby={["weekly-fileName-hint", errors.fileName ? "weekly-fileName-error" : null].filter(Boolean).join(" ")}
                  className="min-w-0 rounded-r-none font-medium"
                />
                <span
                  aria-hidden
                  className="inline-flex h-11 shrink-0 items-center rounded-r-lg border border-l-0 border-stone-300 bg-stone-100 px-3 text-stone-600"
                >
                  .pptx
                </span>
              </div>
              <p id="weekly-fileName-hint" className="text-sm text-stone-600">
                {t("presentations.fileNameHelp", { name: DEFAULT_FILE_NAMES[settings.type] })}
              </p>
              {errors.fileName ? <FieldError id="weekly-fileName-error">{t(errors.fileName)}</FieldError> : null}
            </div>
          </Row>
          <Row heading={t("presentations.cover")}>
            <CoverPicker
              id={fieldElementId("coverImageId")}
              type={settings.type}
              imageId={settings.coverImageId}
              onChange={setCover}
              error={errors.coverImageId}
              disabled={busy}
              onUploadingChange={setUploading}
            />
          </Row>
          </div>
        </div>
        <div className="space-y-4 border-t border-stone-200 px-5 py-4">
          {formError ? <FormAlert>{t(formError.message, formError.params)}</FormAlert> : null}
          <Button
            size="lg"
            onClick={() => generate(settings, "form")}
            loading={pending === "form"}
            disabled={busy || uploading}
            icon={<FileText className="size-5" aria-hidden />}
          >
            {t("presentations.generate")}
          </Button>
          <p role="status" className="text-sm text-stone-600 empty:hidden">
            {pending !== null ? t("presentations.generating") : null}
          </p>
        </div>
      </Card>

      {presentation && files.length > 0 ? (
        <Card>
          <CardHeader title={t("presentations.results")} />
          {changed ? (
            <p className="mx-5 mt-4 flex items-start gap-1.5 rounded-lg bg-amber-50 px-3 py-2 text-sm font-medium text-amber-900">
              <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
              {t("presentations.changed")}
            </p>
          ) : null}
          <ul className="divide-y divide-stone-100">
            {files.map((file) => (
              <FileRow
                key={file.id}
                file={file}
                busy={busy || uploading}
                retrying={pending === file.id}
                onRetry={() => generate(settingsOf(file), file.id)}
              />
            ))}
          </ul>
        </Card>
      ) : null}

      <ConfirmDialog
        open={deleting !== null}
        onClose={() => setDeleting(null)}
        title={t("presentations.deleteTitle")}
        confirmLabel={t("common.delete")}
        onConfirm={deleteWeek}
        pending={deleting === "deleting"}
      >
        <p>{t("presentations.deleteText")}</p>
      </ConfirmDialog>
      <LeaveDialog blocker={blocker} text={t("presentations.unsavedText")} />
    </div>
  );
}

function Row({
  heading,
  htmlFor,
  headingId,
  className,
  children,
}: {
  heading: string;
  htmlFor?: string;
  headingId?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={cn("grid gap-2 px-5 py-4 sm:grid-cols-[9.5rem_1fr] sm:gap-4", className)}>
      {htmlFor ? (
        <label htmlFor={htmlFor} className="text-[15px] font-semibold text-stone-900 sm:pt-2.5">
          {heading}
        </label>
      ) : (
        <h3 id={headingId} className="text-[15px] font-semibold text-stone-900 sm:pt-2.5">
          {heading}
        </h3>
      )}
      <div className="min-w-0">{children}</div>
    </div>
  );
}

function FileRow({ file, busy, retrying, onRetry }: { file: Generation; busy: boolean; retrying: boolean; onRetry: () => void }) {
  const { t, locale } = useI18n();
  const succeeded = file.status === "succeeded";
  const details = [
    succeeded && file.slideCount != null ? t("presentations.slides", { count: file.slideCount }) : null,
    succeeded && file.sizeBytes != null ? formatBytes(file.sizeBytes, localeTag(locale)) : null,
    formatDateTime(file.createdAt, locale),
    file.createdByName,
  ].filter(Boolean);

  return (
    <li className="flex flex-wrap items-start gap-3 px-5 py-4">
      <span
        className={cn(
          "flex size-10 shrink-0 items-center justify-center rounded-lg",
          succeeded ? "bg-emerald-50 text-emerald-700" : "bg-red-50 text-red-700",
        )}
      >
        {succeeded ? <FileText className="size-5" aria-hidden /> : <FileX className="size-5" aria-hidden />}
      </span>
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-2 font-semibold text-stone-900">
          {file.fileName}
          <span className="font-normal text-stone-600">{t(`presentations.type.${file.presentationType}`)}</span>
          {!file.current ? <Badge tone="gold">{t("presentations.outdated")}</Badge> : null}
        </p>
        <p className="text-sm text-stone-600">{details.join(" · ")}</p>
        {!succeeded ? <p className="mt-1 text-sm font-medium text-red-700">{t((file.errorMessage ?? "errors.generationFailed") as MessageKey)}</p> : null}
        {file.warnings.length > 0 ? (
          <ul className="mt-1.5 space-y-1">
            {file.warnings.map((warning, index) => (
              <li key={index} className="flex items-start gap-1.5 text-sm text-amber-900">
                <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
                <span>{warningText(t, warning)}</span>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
      {succeeded ? (
        <a href={fileUrl(file)} download className={buttonClasses({ variant: "secondary", size: "sm" })}>
          <Download className="size-4" aria-hidden />
          {t("presentations.download")}
        </a>
      ) : (
        <Button size="sm" onClick={onRetry} loading={retrying} disabled={busy} icon={<RotateCcw className="size-4" aria-hidden />}>
          {t("presentations.retry")}
        </Button>
      )}
    </li>
  );
}
