import { useQueryClient } from "@tanstack/react-query";
import { FilePen, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { api, errorOf } from "@/api/client";
import { keys, usePresentationDrafts } from "@/api/queries";
import type { PresentationDraft } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/dialog";
import { IconButton } from "@/components/ui/icon-button";
import { formatDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n/client";
import { draftName } from "@/lib/presentations";

/**
 * "Bản nháp": weeks saved without a PowerPoint file for their input as it is now (new weeks, and
 * weeks changed since their files were made), to go on with them or delete them. The week open on
 * the page is left out; nothing is shown when there is no other draft.
 */
export function DraftList({ currentId }: { currentId: number | null }) {
  const { t, locale } = useI18n();
  const queryClient = useQueryClient();
  const drafts = usePresentationDrafts();
  const [deleting, setDeleting] = useState<{ draft: PresentationDraft; pending: boolean } | null>(null);
  if (!drafts.data) return null;
  const items = drafts.data.items.filter((draft) => draft.id !== currentId);
  if (items.length === 0) return null;
  const older = drafts.data.total - drafts.data.items.length;

  async function deleteDraft(draft: PresentationDraft) {
    setDeleting({ draft, pending: true });
    try {
      await api(`/presentations/${draft.id}`, { method: "DELETE" });
      toast.success(t("presentations.draftDeleted"));
      queryClient.removeQueries({ queryKey: keys.presentation(draft.id) });
      void queryClient.invalidateQueries({ queryKey: keys.presentationDrafts });
      void queryClient.invalidateQueries({ queryKey: ["presentation-history"] });
      void queryClient.invalidateQueries({ queryKey: ["activity"] });
      setDeleting(null);
    } catch (error) {
      toast.error(t(errorOf(error).message));
      setDeleting({ draft, pending: false });
    }
  }

  return (
    <Card>
      <CardHeader title={t("presentations.drafts")} description={t("presentations.draftsHelp")} />
      <ul className="divide-y divide-stone-100">
        {items.map((draft) => {
          const saved = formatDateTime(draft.updatedAt, locale);
          const name = draftName(draft);
          return (
            <li key={draft.id} className="flex flex-wrap items-start gap-x-3 gap-y-1 px-5 py-3">
              <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-amber-50 text-amber-800">
                <FilePen className="size-5" aria-hidden />
              </span>
              <div className="min-w-0 flex-1">
                <p className="flex flex-wrap items-center gap-x-2 gap-y-1 font-semibold text-stone-900">
                  {t(`presentations.type.${draft.presentationType ?? "THU_NAM"}`)}
                  {name ? <span className="font-normal text-stone-600">{name}.pptx</span> : null}
                  {draft.hasFiles ? <Badge tone="gold">{t("presentations.draftChanged")}</Badge> : null}
                </p>
                <p className="line-clamp-2 text-sm text-stone-700">
                  {draft.songs.length > 0 ? draft.songs.join(" · ") : t("presentations.draftNoSongs")}
                </p>
                <p className="text-sm text-stone-600">
                  {[t("presentations.draftUpdated", { date: saved }), draft.updatedByName].filter(Boolean).join(" · ")}
                </p>
              </div>
              {/* Under the text on a phone, beside it on a wider screen. */}
              <div className="flex shrink-0 items-center gap-1 max-sm:w-full max-sm:pl-11 sm:self-center">
                <Link
                  to={`/presentations/${draft.id}`}
                  className="px-2 py-1 text-sm font-medium text-brand-800 underline-offset-2 hover:underline"
                >
                  {t("presentations.continueDraft")}
                </Link>
                <IconButton
                  label={t("presentations.deleteDraft", { date: saved })}
                  danger
                  disabled={deleting?.pending}
                  onClick={() => setDeleting({ draft, pending: false })}
                >
                  <Trash2 className="size-4" />
                </IconButton>
              </div>
            </li>
          );
        })}
      </ul>
      {older > 0 ? <p className="px-5 pb-4 text-sm text-stone-600">{t("presentations.draftsMore", { count: older })}</p> : null}
      <ConfirmDialog
        open={deleting !== null}
        onClose={() => setDeleting(null)}
        title={t("presentations.deleteDraftTitle")}
        confirmLabel={t("common.delete")}
        onConfirm={() => deleting && deleteDraft(deleting.draft)}
        pending={deleting?.pending}
      >
        <p>{t(deleting?.draft.hasFiles ? "presentations.deleteText" : "presentations.deleteDraftText")}</p>
      </ConfirmDialog>
    </Card>
  );
}
