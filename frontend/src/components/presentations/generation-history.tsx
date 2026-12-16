import { Download, History } from "lucide-react";
import { Link } from "react-router";
import { usePresentationHistory } from "@/api/queries";
import type { GenerationBatch } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { Pagination } from "@/components/ui/pagination";
import { LoadError } from "@/components/ui/query-state";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n/client";
import { batchKind, fileUrl, snapshotSongs, SONG_SECTIONS } from "@/lib/presentations";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 20;

/** Every click on "Tạo PowerPoint", newest first, with its file (old files stay downloadable). */
export function GenerationHistory({
  currentId,
  page,
  hrefFor,
}: {
  currentId: number | null;
  page: number;
  hrefFor: (page: number) => string;
}) {
  const { t } = useI18n();
  const history = usePresentationHistory(page);

  return (
    <Card>
      <CardHeader title={t("presentations.history")} />
      {history.isPending ? (
        <div className="space-y-3 p-5">
          <Skeleton className="h-16" />
          <Skeleton className="h-16" />
        </div>
      ) : history.isError ? (
        <div className="p-5">
          <LoadError error={history.error} retry={() => history.refetch()} />
        </div>
      ) : history.data.items.length === 0 ? (
        <p className="flex items-center gap-2 px-5 py-6 text-[15px] text-stone-600">
          <History className="size-5 shrink-0 text-stone-400" aria-hidden />
          {t("presentations.historyEmpty")}
        </p>
      ) : (
        <div className={cn("transition-opacity", history.isPlaceholderData && "opacity-60")}>
          <ol className="divide-y divide-stone-100">
            {history.data.items.map((batch) => (
              <BatchRow key={batch.batch} batch={batch} current={batch.presentationId === currentId} />
            ))}
          </ol>
          <div className="px-5 pb-5">
            <Pagination page={page} pageCount={Math.max(1, Math.ceil(history.data.total / PAGE_SIZE))} hrefFor={hrefFor} t={t} />
          </div>
        </div>
      )}
    </Card>
  );
}

function BatchRow({ batch, current }: { batch: GenerationBatch; current: boolean }) {
  const { t, locale } = useI18n();
  const songs = SONG_SECTIONS.flatMap((section) => snapshotSongs(batch.inputs, section).map((song) => song.title));

  return (
    <li className={cn("space-y-2 px-5 py-4", current && "bg-brand-50/50")}>
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <div className="min-w-0">
          <p className="font-semibold text-stone-900">{t(`presentations.type.${batchKind(batch)}`)}</p>
          <p className="text-sm text-stone-600">
            {[formatDateTime(batch.createdAt, locale), batch.createdByName].filter(Boolean).join(" · ")}
          </p>
        </div>
        {current ? (
          <Badge tone="brand">{t("presentations.openNow")}</Badge>
        ) : (
          <Link to={`/presentations/${batch.presentationId}`} className="text-sm font-medium text-brand-800 underline-offset-2 hover:underline">
            {t("presentations.open")}
          </Link>
        )}
      </div>
      {songs.length > 0 ? <p className="line-clamp-2 text-sm text-stone-700">{songs.join(" · ")}</p> : null}
      <ul className="flex flex-wrap gap-2">
        {batch.generations.map((file) =>
          file.status === "succeeded" ? (
            <li key={file.id}>
              <a
                href={fileUrl(file)}
                download
                className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3 text-sm font-medium text-stone-800 shadow-sm hover:bg-stone-50"
              >
                <Download className="size-4" aria-hidden />
                {file.fileName}
              </a>
            </li>
          ) : (
            <li key={file.id}>
              <Badge tone="danger" className="h-9 px-3 text-sm">
                {file.fileName} · {t("presentations.status.failed")}
              </Badge>
            </li>
          ),
        )}
      </ul>
    </li>
  );
}
