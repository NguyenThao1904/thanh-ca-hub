import { useQueryClient } from "@tanstack/react-query";
import { Download, FileText, FileX, RotateCcw, Trash2, TriangleAlert } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { api, errorOf, type ActionError } from "@/api/client";
import { keys } from "@/api/queries";
import type { GenerateInput, Generation, PresentationType, SongRef, WeeklyPresentation } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Field, FormAlert, Input, Textarea } from "@/components/ui/field";
import { LeaveDialog, useLeaveGuard } from "@/components/ui/leave-guard";
import { formatBytes } from "@/lib/files";
import { formatDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n/client";
import { localeTag, type MessageKey } from "@/lib/i18n/config";
import {
  bothReady,
  emptyValues,
  fileUrl,
  hasInput,
  isSongSection,
  latestFiles,
  sameInput,
  valuesFrom,
  WEEKLY_ROWS,
  warningText,
  weeklyInput,
  zipUrl,
  type WeeklyRow,
  type WeeklyValues,
} from "@/lib/presentations";
import { cn } from "@/lib/utils";
import { SongPicker } from "./song-picker";

type Pending = PresentationType | "both" | null;

/** The fields as they appear on the page (to focus the first one the server complains about). */
const FIELD_ORDER = ["nhapLe", "dapCaTitle", "dapCaText", "alleluiaText", "dangLe", "hiepLe", "ketLe"];

/**
 * The week's input, always in the order of the Mass, and the three actions. Each action saves
 * the input (the first time, as a new week) and builds the requested decks on the server.
 */
export function WeeklyForm({ presentation }: { presentation: WeeklyPresentation | null }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [values, setValues] = useState<WeeklyValues>(() => (presentation ? valuesFrom(presentation) : emptyValues()));
  const [errors, setErrors] = useState<Record<string, MessageKey>>({});
  const [formError, setFormError] = useState<ActionError | null>(null);
  const [pending, setPending] = useState<Pending>(null);
  const [deleting, setDeleting] = useState<"confirm" | "deleting" | null>(null);
  const busy = pending !== null || deleting === "deleting";

  const changed = presentation ? !sameInput(values, presentation) : hasInput(values);
  const { blocker, allowLeave } = useLeaveGuard(changed);

  function clearError(field: string) {
    setErrors((current) => {
      if (!(field in current)) return current;
      const next = { ...current };
      delete next[field];
      return next;
    });
  }

  function setSong(row: WeeklyRow, song: SongRef | null) {
    if (!isSongSection(row)) return;
    setValues((current) => ({ ...current, songs: { ...current.songs, [row]: song } }));
    clearError(row);
  }

  function setText(field: "dapCaTitle" | "dapCaText" | "alleluiaText", value: string) {
    setValues((current) => ({ ...current, [field]: value }));
    clearError(field);
  }

  async function generate(types: PresentationType[], which: Pending) {
    if (busy) return;
    setPending(which);
    setFormError(null);
    setErrors({});
    try {
      const body: GenerateInput = { ...weeklyInput(values), presentationId: presentation?.id ?? null, types };
      const result = await api<WeeklyPresentation>("/presentations/generate", { method: "POST", body });
      queryClient.setQueryData(keys.presentation(result.id), result);
      void queryClient.invalidateQueries({ queryKey: ["presentation-history"] });
      void queryClient.invalidateQueries({ queryKey: ["activity"] });
      const batch = result.generations.filter((file) => file.batch === result.generations[0]?.batch);
      if (batch.some((file) => file.status === "failed")) toast.error(t("presentations.someFailed"));
      else toast.success(t("presentations.created"));
      if (presentation?.id !== result.id) {
        // The new week now has an address: /presentations/<id>.
        allowLeave();
        navigate(`/presentations/${result.id}`, { replace: true });
      }
    } catch (error) {
      const failure = errorOf(error);
      setFormError(failure);
      setErrors(failure.fieldErrors ?? {});
      const first = FIELD_ORDER.find((field) => failure.fieldErrors?.[field]);
      if (first) window.setTimeout(() => document.getElementById(`weekly-${first}`)?.focus(), 0);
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

  function row(name: WeeklyRow) {
    const heading = t(`presentations.section.${name}`);
    if (isSongSection(name)) {
      return (
        // The heading labels the search box; a chosen song is a group named after the row.
        <Row key={name} heading={heading} htmlFor={values.songs[name] ? undefined : `weekly-${name}`}>
          <SongPicker
            id={`weekly-${name}`}
            label={heading}
            value={values.songs[name]}
            onChange={(song) => setSong(name, song)}
            error={errors[name]}
            disabled={busy}
          />
        </Row>
      );
    }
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
        <div className="space-y-4 border-t border-stone-200 px-5 py-4">
          {formError ? <FormAlert>{t(formError.message, formError.params)}</FormAlert> : null}
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" size="lg" onClick={() => generate(["THU_NAM"], "THU_NAM")} loading={pending === "THU_NAM"} disabled={busy}>
              {t("presentations.generateThu")}
            </Button>
            <Button variant="secondary" size="lg" onClick={() => generate(["CN"], "CN")} loading={pending === "CN"} disabled={busy}>
              {t("presentations.generateCn")}
            </Button>
            <Button size="lg" onClick={() => generate(["THU_NAM", "CN"], "both")} loading={pending === "both"} disabled={busy}>
              {t("presentations.generateBoth")}
            </Button>
          </div>
          <p role="status" className="text-sm text-stone-600 empty:hidden">
            {pending ? t("presentations.generating") : null}
          </p>
        </div>
      </Card>

      {presentation && files.length > 0 ? (
        <Card>
          <CardHeader
            title={t("presentations.results")}
            actions={
              bothReady(presentation) ? (
                <a href={zipUrl(presentation.id)} download className={buttonClasses({ size: "sm" })}>
                  <Download className="size-4" aria-hidden />
                  {t("presentations.downloadBoth")}
                </a>
              ) : null
            }
          />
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
                busy={busy}
                retrying={pending === file.presentationType}
                onRetry={() => generate([file.presentationType], file.presentationType)}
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

function Row({ heading, htmlFor, children }: { heading: string; htmlFor?: string; children: ReactNode }) {
  return (
    <div className="grid gap-2 px-5 py-4 sm:grid-cols-[9.5rem_1fr] sm:gap-4">
      {htmlFor ? (
        <label htmlFor={htmlFor} className="text-[15px] font-semibold text-stone-900 sm:pt-2.5">
          {heading}
        </label>
      ) : (
        <h3 className="text-[15px] font-semibold text-stone-900 sm:pt-2.5">{heading}</h3>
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
