import { Badge } from "@/components/ui/badge";
import { useI18n } from "@/lib/i18n/client";
import { cn } from "@/lib/utils";

/** "✓ Có dữ liệu trình chiếu" or "⚠ Chưa có dữ liệu trình chiếu": can the song go into the weekly PowerPoint? */
export function PresentationStatus({ hasLyrics, wrap = false, className }: { hasLyrics: boolean; wrap?: boolean; className?: string }) {
  const { t } = useI18n();
  return (
    <Badge tone={hasLyrics ? "success" : "gold"} className={cn(wrap && "whitespace-normal", className)}>
      {t(hasLyrics ? "lyrics.status.ready" : "lyrics.status.missing")}
    </Badge>
  );
}
