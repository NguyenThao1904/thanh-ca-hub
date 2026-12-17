import { ChevronLeft, ChevronRight, RotateCcw, X } from "lucide-react";
import { useState, type DragEvent } from "react";
import { useChosenSong } from "@/api/queries";
import type { SongRef } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ChipButton } from "@/components/ui/chip-button";
import { useI18n } from "@/lib/i18n/client";
import { chosenOrder, moveItem, orderBlocks, orderSlideCount, orderText, songOrder, type OrderBlock } from "@/lib/presentations";
import { cn } from "@/lib/utils";

const ORDER_TYPE = "application/x-thanhca-song-order";

type Props = {
  id: string;
  song: SongRef;
  /** The order chosen this week; null for the song's own order. */
  sequence: string[] | null;
  /** Called with null when the order is the song's own again. */
  onChange: (sequence: string[] | null) => void;
  disabled?: boolean;
};

/** The first line of a verse or the chorus, to recognise it. */
function firstLine(block: OrderBlock) {
  return (block.slides[0] ?? "").split("\n")[0];
}

/**
 * "Thứ tự hát": the verses and choruses of a chosen song in the order they are projected this
 * week. It starts as the song's own order; the admin can move, leave out or add verses and the
 * chorus (e.g. 1, 2, ĐK, 3, ĐK), for this week only. Nothing shows for a song without lyrics.
 */
export function SongOrder({ id, song, sequence, onChange, disabled = false }: Props) {
  const { t } = useI18n();
  // The same query as the song picker's, so the lyrics are fetched once.
  const detail = useChosenSong(song.id);
  const [dragged, setDragged] = useState<number | null>(null);
  const [dropAt, setDropAt] = useState<number | null>(null);

  const data = detail.data?.id === song.id ? detail.data : null;
  if (!data) return detail.isPending ? <p className="text-sm text-stone-500">{t("presentations.orderLoading")}</p> : null;
  if (!data.lyrics) return null;

  const blocks = orderBlocks(data.lyrics);
  const own = data.presentationSequence ?? [];
  const order = songOrder(sequence, blocks, own);
  const custom = sequence !== null;
  const block = (blockId: string) => blocks.find((item) => item.id === blockId);
  const name = (item: OrderBlock) => (item.chorus ? t("lyrics.chorus") : t("lyrics.verse", { label: item.label }));

  function update(next: string[]) {
    onChange(chosenOrder(next, own));
  }

  function onDragOver(event: DragEvent<HTMLLIElement>, index: number) {
    if (dragged === null || !event.dataTransfer.types.includes(ORDER_TYPE)) return;
    event.preventDefault();
    const rect = event.currentTarget.getBoundingClientRect();
    const position = event.clientX > rect.left + rect.width / 2 ? index + 1 : index;
    setDropAt((current) => (current === position ? current : position));
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    if (dragged !== null && dropAt !== null) update(moveItem(order, dragged, dropAt > dragged ? dropAt - 1 : dropAt));
    setDragged(null);
    setDropAt(null);
  }

  return (
    <section aria-labelledby={`${id}-title`} className="rounded-lg border border-stone-200 bg-stone-50/70 px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <h4 id={`${id}-title`} className="text-sm font-semibold text-stone-800">
          {t("presentations.order")}
        </h4>
        <Badge tone={custom ? "gold" : "neutral"}>{custom ? t("presentations.orderCustom") : t("presentations.orderOwn")}</Badge>
        {order.length > 0 ? (
          <span className="text-sm text-stone-500">{t("lyrics.projectedCount", { count: orderSlideCount(order, blocks) })}</span>
        ) : null}
      </div>

      {order.length > 0 ? (
        <ol className="mt-2 flex flex-wrap items-center gap-1.5" aria-label={t("presentations.order")} aria-describedby={`${id}-help`}>
          {order.map((blockId, index) => {
            const item = block(blockId);
            const label = item?.label ?? "?";
            const chorus = item?.chorus ?? false;
            return (
              <li
                // The same verse can be sung twice (ĐK): the place identifies the chip.
                key={`${index}-${blockId}`}
                draggable={!disabled}
                onDragStart={(event) => {
                  event.dataTransfer.setData(ORDER_TYPE, String(index));
                  event.dataTransfer.effectAllowed = "move";
                  setDragged(index);
                }}
                onDragEnd={() => {
                  setDragged(null);
                  setDropAt(null);
                }}
                onDragOver={(event) => onDragOver(event, index)}
                onDrop={onDrop}
                title={item ? `${label}: ${firstLine(item)}\n${t("lyricsEditor.dragChip")}` : t("lyricsEditor.dragChip")}
                className={cn(
                  "relative flex h-9 items-center rounded-lg pl-2.5 ring-1 ring-inset",
                  !disabled && "cursor-grab active:cursor-grabbing",
                  chorus ? "bg-gold-50 text-gold-700 ring-gold-200" : "bg-white text-brand-800 ring-brand-200",
                  dragged === index && "opacity-40",
                  dropAt === index && dragged !== null && "before:absolute before:inset-y-0 before:-left-1 before:w-0.5 before:rounded before:bg-brand-500",
                  dropAt === index + 1 &&
                    dragged !== null &&
                    index === order.length - 1 &&
                    "after:absolute after:inset-y-0 after:-right-1 after:w-0.5 after:rounded after:bg-brand-500",
                )}
              >
                <span className="mr-1 text-xs text-stone-400 tabular" aria-hidden>
                  {index + 1}.
                </span>
                <span className={cn("mr-0.5 font-mono text-sm font-semibold", chorus && "italic")}>{label}</span>
                <ChipButton
                  label={t("lyricsEditor.moveEarlier", { label, n: index + 1 })}
                  disabled={disabled || index === 0}
                  onClick={() => update(moveItem(order, index, index - 1))}
                >
                  <ChevronLeft className="size-4" />
                </ChipButton>
                <ChipButton
                  label={t("lyricsEditor.moveLater", { label, n: index + 1 })}
                  disabled={disabled || index === order.length - 1}
                  onClick={() => update(moveItem(order, index, index + 1))}
                >
                  <ChevronRight className="size-4" />
                </ChipButton>
                <ChipButton
                  label={t("lyricsEditor.removeFromSequence", { label, n: index + 1 })}
                  disabled={disabled}
                  onClick={() => update(order.filter((_, at) => at !== index))}
                >
                  <X className="size-4" />
                </ChipButton>
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="mt-2 text-sm font-medium text-amber-900">{t("presentations.orderEmpty")}</p>
      )}

      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <span className="text-sm text-stone-600">{t("presentations.orderAdd")}</span>
        {blocks.map((item) => (
          <Button
            key={item.id}
            variant="secondary"
            size="sm"
            className={cn("h-8 px-2.5 font-mono", item.chorus && "italic")}
            onClick={() => update([...order, item.id])}
            disabled={disabled}
            title={firstLine(item)}
            aria-label={t("presentations.orderAddLabel", { name: name(item) })}
          >
            + {item.label}
          </Button>
        ))}
        {custom ? (
          <Button variant="ghost" size="sm" className="h-8" onClick={() => onChange(null)} disabled={disabled} icon={<RotateCcw className="size-4" aria-hidden />}>
            {t("presentations.orderReset", { order: orderText(own, blocks) })}
          </Button>
        ) : null}
      </div>

      {/* Read with the list; on screen the arrows, × and the badge say the same. */}
      <p id={`${id}-help`} className="sr-only">
        {t("presentations.orderHelp")}
      </p>

      <details className="mt-2 text-sm">
        <summary className="cursor-pointer font-medium text-brand-800 hover:underline">{t("presentations.orderLyrics")}</summary>
        <dl className="mt-1.5 space-y-1.5">
          {blocks.map((item) => (
            <div key={item.id} className="flex gap-2">
              <dt className={cn("w-8 shrink-0 font-mono font-semibold", item.chorus ? "text-gold-700 italic" : "text-brand-800")}>{item.label}</dt>
              <dd className="min-w-0 whitespace-pre-line text-stone-700">{item.slides.join("\n")}</dd>
            </div>
          ))}
        </dl>
      </details>
    </section>
  );
}
