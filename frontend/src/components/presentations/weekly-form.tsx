import { useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Download, FileText, FileX, Plus, RotateCcw, Save, Trash2, TriangleAlert } from "lucide-react";
import { useEffect, useEffectEvent, useRef, useState, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { api, errorOf, type ActionError } from "@/api/client";
import { keys } from "@/api/queries";
import type { Generation, PresentationType, SongRef, SongSection, WeeklyPresentation } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Field, FieldError, FormAlert, Input, Select, Textarea } from "@/components/ui/field";
import { IconButton } from "@/components/ui/icon-button";
import { useLeaveGuard } from "@/components/ui/leave-guard";
import { formatBytes } from "@/lib/files";
import { formatDateTime, formatTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n/client";
import { localeTag, type MessageKey } from "@/lib/i18n/config";
import {
  alleluiaParts,
  coverLines,
  deckSettingsFrom,
  emptyValues,
  fieldElementId,
  fieldOrder,
  fileUrl,
  framedAlleluia,
  generateInput,
  IDLE_SAVE_MS,
  isSongSection,
  latestFiles,
  LITURGICAL_YEARS,
  MAX_FILE_NAME_LENGTH,
  MAX_SONGS,
  moveItem,
  normalized,
  PRESENTATION_TYPES,
  sameInput,
  SEASON_CODES,
  settingsOf,
  songField,
  songSlot,
  typedName,
  unsavedWork,
  usualFileName,
  valuesFrom,
  WEEKLY_ROWS,
  warningText,
  withDeck,
  withType,
  type DeckSettings,
  type LiturgicalWeek,
  type SongSlot,
  type WeeklyRow,
  type WeeklyValues,
} from "@/lib/presentations";
import { cn } from "@/lib/utils";
import { CoverPicker } from "./cover-picker";
import { SongOrder } from "./song-order";
import { SongPicker } from "./song-picker";

/** The field of each part of the week, as in the server's messages. */
const WEEK_FIELDS: Record<keyof LiturgicalWeek, string> = { number: "weekNumber", year: "liturgicalYear", season: "season" };

/** "form": the Tạo PowerPoint button; a number: the file being made again. */
type Pending = "form" | number | null;
/** Who saves a draft: the Lưu nháp button, the form after 3 minutes unused, or leaving the page. */
type DraftMode = "manual" | "idle" | "leave";
type DraftStatus = { saved: string; auto: boolean } | { error: ActionError } | null;
/** Leaving for another page with unsaved work: saving it first, or asking (busy, or not saved). */
type Leaving = "saving" | "busy" | { error: ActionError } | null;

const ACTIVITY_EVENTS = ["pointerdown", "pointermove", "keydown", "wheel", "scroll", "touchstart"] as const;

function focusLater(id: string) {
  window.setTimeout(() => document.getElementById(id)?.focus(), 0);
}

/**
 * The week's input, always in the order of the Mass, then the deck to make: Thứ Năm or Chúa Nhật,
 * its file name and first-slide picture. "Tạo PowerPoint" saves the input (the first time, as a
 * new week) and builds that one deck on the server. "Lưu nháp" saves it as it is, complete or not;
 * the form also does so on its own when the admin goes to another page or leaves it unused for 3
 * minutes. A new week saved this way gets its address through onCreated.
 */
export function WeeklyForm({
  presentation,
  onCreated,
}: {
  presentation: WeeklyPresentation | null;
  onCreated: (id: number) => void;
}) {
  const { t, locale } = useI18n();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [values, setValues] = useState<WeeklyValues>(() => (presentation ? valuesFrom(presentation) : emptyValues()));
  const [errors, setErrors] = useState<Record<string, MessageKey>>({});
  const [formError, setFormError] = useState<ActionError | null>(null);
  const [settings, setSettings] = useState<DeckSettings>(() => deckSettingsFrom(presentation));
  const [uploading, setUploading] = useState(false);
  const [pending, setPending] = useState<Pending>(null);
  const [saving, setSaving] = useState<DraftMode | null>(null);
  const [draftStatus, setDraftStatus] = useState<DraftStatus>(null);
  const [leaving, setLeaving] = useState<Leaving>(null);
  const [deleting, setDeleting] = useState<"confirm" | "deleting" | null>(null);
  // The fields stay usable while a draft is saved; only the buttons wait.
  const busy = pending !== null || deleting === "deleting";
  const acting = busy || uploading || saving !== null;
  // The field to focus after a refused request, once the form is enabled again (a disabled field
  // cannot take the focus).
  const focusAfterRequest = useRef<string | null>(null);
  useEffect(() => {
    if (busy || !focusAfterRequest.current) return;
    document.getElementById(focusAfterRequest.current)?.focus();
    focusAfterRequest.current = null;
  });

  // The input differs from the one the files were made from.
  const changed = presentation ? !sameInput(values, presentation) : false;
  // Something not saved yet: the input, the day, a picture uploaded or a name typed.
  const unsaved = unsavedWork(values, settings, presentation);
  const { blocker, allowLeave } = useLeaveGuard(unsaved);

  // Unused for IDLE_SAVE_MS (nothing typed, clicked, scrolled): the draft is saved, once per pause.
  const lastActivity = useRef(0);
  const idleSavedFor = useRef(0);
  const saveWhenIdle = useEffectEvent(() => {
    const since = lastActivity.current;
    if (!unsaved || acting || blocker.state === "blocked") return;
    if (Date.now() - since < IDLE_SAVE_MS || idleSavedFor.current === since) return;
    idleSavedFor.current = since;
    void saveDraft("idle");
  });
  useEffect(() => {
    const mark = () => {
      lastActivity.current = Date.now();
    };
    mark();
    for (const name of ACTIVITY_EVENTS) window.addEventListener(name, mark, { capture: true, passive: true });
    const timer = window.setInterval(() => saveWhenIdle(), 5000);
    return () => {
      for (const name of ACTIVITY_EVENTS) window.removeEventListener(name, mark, { capture: true });
      window.clearInterval(timer);
    };
  }, []);

  // Going to another page: the draft is saved first, then the page changes. A draft being saved
  // is waited for; while a deck is made or a picture uploaded, or if saving fails, the admin chooses.
  const leaveAfterSaving = useEffectEvent(async () => {
    if (leaving !== null || saving !== null) return;
    if (busy || uploading) {
      setLeaving("busy");
      return;
    }
    if (!unsaved) {
      allowLeave();
      blocker.proceed?.();
      return;
    }
    setLeaving("saving");
    const failure = await saveDraft("leave");
    if (failure) {
      setLeaving({ error: failure });
      return;
    }
    toast.success(t("presentations.draftAutoSaved"));
    setLeaving(null);
    allowLeave();
    blocker.proceed?.();
  });
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    const timer = window.setTimeout(() => void leaveAfterSaving(), 0);
    return () => window.clearTimeout(timer);
  }, [blocker.state, saving]);

  function clearError(field: string) {
    setErrors((current) => {
      if (!(field in current)) return current;
      const next = { ...current };
      delete next[field];
      return next;
    });
  }

  function setSlot(section: SongSection, index: number, change: Partial<SongSlot>) {
    setValues((current) => ({
      ...current,
      songs: { ...current.songs, [section]: current.songs[section].map((slot, at) => (at === index ? { ...slot, ...change } : slot)) },
    }));
    clearError(songField(section, index));
  }

  /** Another song starts with its own order. */
  function setSong(section: SongSection, index: number, song: SongRef | null) {
    setSlot(section, index, { song, sequence: null });
  }

  function setSequence(section: SongSection, index: number, sequence: string[] | null) {
    setSlot(section, index, { sequence });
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

  function setWeek(week: Partial<LiturgicalWeek>) {
    setSettings((current) => withDeck(current, { week }));
    for (const part of Object.keys(week) as (keyof LiturgicalWeek)[]) clearError(WEEK_FIELDS[part]);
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

  /** The week as the server now keeps it: shown everywhere, and the form goes on with it. */
  async function keepSaved(result: WeeklyPresentation, sent: DeckSettings) {
    await queryClient.cancelQueries({ queryKey: keys.presentation(result.id) });
    queryClient.setQueryData(keys.presentation(result.id), result);
    void queryClient.invalidateQueries({ queryKey: keys.presentationDrafts });
    void queryClient.invalidateQueries({ queryKey: ["activity"] });
    // The name as the server keeps it ("a/b" becomes "a-b"), unless it was changed meanwhile.
    setSettings((current) => (current === sent ? deckSettingsFrom(result) : current));
  }

  /** Builds one deck: the one set up in the form, or a failed file again with its own settings. */
  async function generate(deck: DeckSettings, which: Exclude<Pending, null>) {
    if (acting) return;
    setPending(which);
    setFormError(null);
    setErrors({});
    try {
      const body = generateInput(values, deck, presentation?.id ?? null);
      const result = await api<WeeklyPresentation>("/presentations/generate", { method: "POST", body });
      await keepSaved(result, deck);
      void queryClient.invalidateQueries({ queryKey: ["presentation-history"] });
      setDraftStatus(null);
      if (result.generations[0]?.status === "failed") toast.error(t("presentations.failed"));
      else toast.success(t("presentations.created", { name: result.generations[0]?.fileName ?? "" }));
      if (presentation?.id !== result.id) {
        // The new week now has an address: /presentations/<id>.
        allowLeave();
        onCreated(result.id);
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

  /**
   * Saves the week as it is, with the deck set up ("Lưu nháp"). Returns the error, if any: the
   * button shows it like "Tạo PowerPoint"; saving on its own only marks the fields concerned.
   */
  async function saveDraft(mode: DraftMode): Promise<ActionError | null> {
    setSaving(mode);
    if (mode === "manual") setFormError(null);
    try {
      const body = generateInput(values, settings, presentation?.id ?? null);
      const result = await api<WeeklyPresentation>("/presentations/draft", { method: "POST", body });
      await keepSaved(result, settings);
      setDraftStatus({ saved: result.updatedAt, auto: mode !== "manual" });
      if (mode === "manual") toast.success(t("presentations.draftSaved"));
      if (mode !== "leave" && presentation?.id !== result.id) {
        allowLeave();
        onCreated(result.id);
      }
      return null;
    } catch (error) {
      const failure = errorOf(error);
      setErrors((current) => ({ ...current, ...failure.fieldErrors }));
      if (mode === "manual") {
        setDraftStatus(null);
        setFormError(failure);
        const first = fieldOrder(values).find((field) => failure.fieldErrors?.[field]);
        if (first) focusAfterRequest.current = fieldElementId(first);
      } else {
        setDraftStatus({ error: failure });
      }
      return failure;
    } finally {
      setSaving(null);
    }
  }

  async function deleteWeek() {
    if (!presentation) return;
    setDeleting("deleting");
    try {
      await api(`/presentations/${presentation.id}`, { method: "DELETE" });
      toast.success(t("presentations.deleted"));
      void queryClient.invalidateQueries({ queryKey: ["presentation-history"] });
      void queryClient.invalidateQueries({ queryKey: keys.presentationDrafts });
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
        <div className="space-y-2">
          <SongPicker
            id={id}
            label={label}
            labelInput={several}
            value={slot.song}
            onChange={(song) => setSong(section, index, song)}
            error={errors[field]}
            disabled={busy}
          />
          {slot.song ? (
            <SongOrder
              id={`${id}-order`}
              song={slot.song}
              sequence={slot.sequence}
              onChange={(sequence) => setSequence(section, index, sequence)}
              disabled={busy}
            />
          ) : null}
        </div>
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
        <div className="space-y-3">
          <Field
            id="weekly-alleluiaText"
            label={t("presentations.alleluiaText")}
            required
            hint={t("presentations.alleluiaHelp")}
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
          {normalized(values.alleluiaText) ? <AlleluiaPreview text={values.alleluiaText} /> : null}
        </div>
      </Row>
    );
  }

  const files = presentation ? latestFiles(presentation) : [];
  const autoSaveError = draftStatus && "error" in draftStatus && unsaved ? draftStatus.error : null;
  let status: string | null = null;
  if (pending !== null) status = t("presentations.generating");
  else if (saving !== null) status = t("presentations.savingDraft");
  else if (autoSaveError) status = t("presentations.draftAutoSaveFailed", { reason: t(autoSaveError.message, autoSaveError.params) });
  else if (draftStatus && "saved" in draftStatus && !unsaved) {
    const time = formatTime(draftStatus.saved, locale);
    status = t(draftStatus.auto ? "presentations.draftAutoSavedAt" : "presentations.draftSavedAt", { time });
  }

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
                disabled={busy || saving !== null}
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
          <Row heading={t("presentations.week")} headingId="weekly-week-label">
            <div role="group" aria-labelledby="weekly-week-label" aria-describedby="weekly-week-hint" className="space-y-1.5">
              <div className="flex flex-wrap items-end gap-3">
                <div className="w-24 space-y-1">
                  <label htmlFor={fieldElementId("weekNumber")} className="block text-sm font-medium text-stone-700">
                    {t("presentations.weekNumber")}
                  </label>
                  <Input
                    id={fieldElementId("weekNumber")}
                    value={settings.week.number}
                    onChange={(event) => setWeek({ number: event.target.value.replace(/\D/g, "") })}
                    inputMode="numeric"
                    maxLength={2}
                    placeholder="1–34"
                    disabled={busy}
                    autoComplete="off"
                    aria-invalid={errors.weekNumber ? true : undefined}
                    className="font-medium"
                  />
                </div>
                <div className="w-24 space-y-1">
                  <label htmlFor={fieldElementId("liturgicalYear")} className="block text-sm font-medium text-stone-700">
                    {t("presentations.weekYear")}
                  </label>
                  <Select
                    id={fieldElementId("liturgicalYear")}
                    value={settings.week.year}
                    onChange={(event) => setWeek({ year: event.target.value as LiturgicalWeek["year"] })}
                    disabled={busy}
                    aria-invalid={errors.liturgicalYear ? true : undefined}
                    className="font-medium"
                  >
                    <option value="">—</option>
                    {LITURGICAL_YEARS.map((year) => (
                      <option key={year} value={year}>
                        {year}
                      </option>
                    ))}
                  </Select>
                </div>
                <div className="w-full space-y-1 sm:w-64">
                  <label htmlFor={fieldElementId("season")} className="block text-sm font-medium text-stone-700">
                    {t("presentations.weekSeason")}
                  </label>
                  <Select
                    id={fieldElementId("season")}
                    value={settings.week.season}
                    onChange={(event) => setWeek({ season: event.target.value as LiturgicalWeek["season"] })}
                    disabled={busy}
                    aria-invalid={errors.season ? true : undefined}
                    className="font-medium"
                  >
                    <option value="">—</option>
                    {SEASON_CODES.map((code) => (
                      <option key={code} value={code}>
                        {code} – {t(`presentations.seasonName.${code}`)}
                      </option>
                    ))}
                  </Select>
                </div>
              </div>
              <p id="weekly-week-hint" className="text-sm text-stone-600">
                {t("presentations.weekHelp")}
              </p>
              {errors.weekNumber ? <FieldError>{t(errors.weekNumber)}</FieldError> : null}
              {errors.liturgicalYear ? <FieldError>{t(errors.liturgicalYear)}</FieldError> : null}
              {errors.season ? <FieldError>{t(errors.season)}</FieldError> : null}
            </div>
          </Row>
          <Row heading={t("presentations.fileName")} htmlFor={fieldElementId("fileName")}>
            <div className="space-y-1.5">
              <div className="flex sm:max-w-sm">
                <Input
                  id={fieldElementId("fileName")}
                  value={settings.fileName}
                  onChange={(event) => setFileName(event.target.value)}
                  placeholder={usualFileName(settings.type, settings.week)}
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
                {t("presentations.fileNameHelp", { name: usualFileName(settings.type, settings.week) })}
                {typedName(settings) ? (
                  <>
                    {" "}
                    <button
                      type="button"
                      className="font-medium text-brand-800 underline underline-offset-2 hover:text-brand-900 disabled:cursor-not-allowed disabled:opacity-60"
                      onClick={() => setFileName(usualFileName(settings.type, settings.week))}
                      disabled={busy}
                    >
                      {t("presentations.useUsualName")}
                    </button>
                  </>
                ) : null}
              </p>
              {errors.fileName ? <FieldError id="weekly-fileName-error">{t(errors.fileName)}</FieldError> : null}
            </div>
          </Row>
          <Row heading={t("presentations.cover")}>
            <CoverPicker
              id={fieldElementId("coverImageId")}
              lines={coverLines(settings.type, settings.week)}
              imageId={settings.coverImageId}
              onChange={setCover}
              error={errors.coverImageId}
              disabled={busy}
              onUploadingChange={setUploading}
            />
          </Row>
          </div>
        </div>
        <div className="space-y-3 border-t border-stone-200 px-5 py-4">
          {formError ? <FormAlert>{t(formError.message, formError.params)}</FormAlert> : null}
          <div className="flex flex-wrap items-center gap-3">
            <Button
              size="lg"
              onClick={() => generate(settings, "form")}
              loading={pending === "form"}
              disabled={acting}
              icon={<FileText className="size-5" aria-hidden />}
            >
              {t("presentations.generate")}
            </Button>
            <Button
              size="lg"
              variant="secondary"
              onClick={() => void saveDraft("manual")}
              loading={saving === "manual"}
              disabled={acting || !unsaved}
              icon={<Save className="size-5" aria-hidden />}
            >
              {t("presentations.saveDraft")}
            </Button>
          </div>
          <p role="status" className={cn("text-sm empty:hidden", autoSaveError ? "font-medium text-amber-900" : "text-stone-600")}>
            {status}
          </p>
          <p className="text-sm text-stone-600">{t("presentations.draftHelp")}</p>
        </div>
      </Card>

      {presentation && files.length > 0 ? (
        <Card>
          <CardHeader title={t("presentations.results")} />
          {/* The form differs from the saved input, or a draft changed it since every file shown. */}
          {changed || files.every((file) => !file.current) ? (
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
                busy={acting}
                retrying={pending === file.id}
                onRetry={() => generate(settingsOf(file, settings.week), file.id)}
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
      <ConfirmDialog
        open={blocker.state === "blocked" && leaving !== null && leaving !== "saving"}
        onClose={() => {
          setLeaving(null);
          blocker.reset?.();
        }}
        title={t("unsaved.title")}
        confirmLabel={t("unsaved.leave")}
        cancelLabel={t("unsaved.stay")}
        onConfirm={() => {
          setLeaving(null);
          allowLeave();
          blocker.proceed?.();
        }}
      >
        {leaving !== null && typeof leaving === "object" ? (
          <>
            <p className="font-medium text-red-800">{t(leaving.error.message, leaving.error.params)}</p>
            <p>{t("presentations.leaveFailedText")}</p>
          </>
        ) : (
          <p>{t("presentations.leaveBusyText")}</p>
        )}
      </ConfirmDialog>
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

/** The Alleluia slide's text as it will be projected: Alleluias added, the word in yellow. */
function AlleluiaPreview({ text }: { text: string }) {
  const { t } = useI18n();
  return (
    <div>
      <p className="text-sm font-medium text-stone-600">{t("presentations.alleluiaPreview")}</p>
      <div className="mt-1 rounded-lg bg-[#002060] px-4 py-3 text-lg leading-snug font-bold text-white shadow-sm sm:text-xl">
        {framedAlleluia(text)
          .split("\n")
          .map((line, index) => (
            <p key={index}>
              {alleluiaParts(line).map((part, at) => (
                <span key={at} className={part.alleluia ? "text-[#ffff00]" : undefined}>
                  {part.text}
                </span>
              ))}
            </p>
          ))}
      </div>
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
