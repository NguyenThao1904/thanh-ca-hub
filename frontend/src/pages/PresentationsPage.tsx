import { Plus } from "lucide-react";
import { useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { isNotFound } from "@/api/client";
import { usePresentation } from "@/api/queries";
import { DraftList } from "@/components/presentations/draft-list";
import { GenerationHistory } from "@/components/presentations/generation-history";
import { WeeklyForm } from "@/components/presentations/weekly-form";
import { ButtonLink } from "@/components/ui/button";
import { PageHeader } from "@/components/ui/page-header";
import { PageSkeleton } from "@/components/ui/page-skeletons";
import { LoadError, NotFound } from "@/components/ui/query-state";
import { formatDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n/client";
import { isDraft } from "@/lib/presentations";
import { useTitle } from "@/lib/title";
import { parseWholeNumber } from "@/lib/utils";

/** Set when a new week's form saved it and moved to its address: that form goes on (not reset). */
type AdoptedState = { adoptedForm?: number } | null;

/**
 * "Tạo PowerPoint": /presentations is a new week, /presentations/:id a saved one. The input is
 * saved by "Tạo PowerPoint" and "Lưu nháp" (also on its own); the drafts are listed above the
 * form, and the history lists every file made, newest first.
 */
export function PresentationsPage() {
  const { t, locale } = useI18n();
  const params = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const id = params.id === undefined ? null : parseWholeNumber(params.id);
  // A new form for every week opened, except when a new week was just saved by its own form:
  // what was typed meanwhile stays.
  const [form, setForm] = useState({ id, key: 0 });
  if (form.id !== id) {
    const adopted = form.id === null && (location.state as AdoptedState)?.adoptedForm === form.key;
    setForm({ id, key: adopted ? form.key : form.key + 1 });
  }
  const presentation = usePresentation(id);
  const historyPage = Math.max(1, parseWholeNumber(searchParams.get("history")) ?? 1);
  const here = id ? `/presentations/${id}` : "/presentations";
  useTitle(t("presentations.title"));

  const notFound = (params.id !== undefined && !id) || (presentation.isError && isNotFound(presentation.error));

  let main;
  if (notFound) {
    main = <NotFound title={t("presentations.notFoundTitle")} text={t("presentations.notFoundText")} />;
  } else if (id && presentation.isPending) {
    main = <PageSkeleton />;
  } else if (id && presentation.isError) {
    main = <LoadError error={presentation.error} retry={() => presentation.refetch()} />;
  } else {
    const saved = id ? (presentation.data ?? null) : null;
    main = (
      <>
        {saved ? (
          <p className="mb-3 text-sm text-stone-600">
            {t(isDraft(saved) ? "presentations.draftWeek" : "presentations.savedWeek", {
              date: formatDateTime(saved.updatedAt, locale),
            })}
            {saved.updatedByName ? ` · ${saved.updatedByName}` : null}
          </p>
        ) : null}
        <WeeklyForm
          key={form.key}
          presentation={saved}
          onCreated={(created) =>
            navigate(`/presentations/${created}`, { replace: true, state: { adoptedForm: form.key } satisfies AdoptedState })
          }
        />
      </>
    );
  }

  return (
    <>
      <PageHeader
        title={t("presentations.title")}
        description={t("presentations.subtitle")}
        actions={
          id ? (
            <ButtonLink href="/presentations" variant="secondary" icon={<Plus className="size-5" aria-hidden />}>
              {t("presentations.newWeek")}
            </ButtonLink>
          ) : null
        }
      />
      <div className="space-y-6">
        <DraftList currentId={id} />
        {main}
        <GenerationHistory
          currentId={id}
          page={historyPage}
          hrefFor={(page) => (page > 1 ? `${here}?history=${page}` : here)}
        />
      </div>
    </>
  );
}
