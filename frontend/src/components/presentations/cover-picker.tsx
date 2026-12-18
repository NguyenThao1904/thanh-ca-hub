import { ImagePlus, RefreshCw, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { api, errorOf } from "@/api/client";
import type { PresentationImage } from "@/api/types";
import { Button } from "@/components/ui/button";
import { FieldError } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { checkFile, formatBytes, IMAGE_ACCEPT, MAX_IMAGE_BYTES } from "@/lib/files";
import { useI18n } from "@/lib/i18n/client";
import { localeTag, type MessageKey } from "@/lib/i18n/config";
import { coverImageUrl } from "@/lib/presentations";
import { prepareImage } from "@/lib/upload";

type CoverPickerProps = {
  /** The id of the main button, focused when the server reports a problem with the picture. */
  id: string;
  /** The text on the first slide (coverLines), shown on the preview; none for the Sunday deck. */
  lines: string[];
  imageId: number | null;
  onChange: (imageId: number | null) => void;
  /** A problem reported by the server when the deck was generated. */
  error?: MessageKey;
  disabled: boolean;
  onUploadingChange: (uploading: boolean) => void;
};

/**
 * The first slide's background picture: uploaded at once (the server crops it to 16:9 and keeps
 * it), then used by the next "Tạo PowerPoint". The preview shows the first slide as it will look.
 */
export function CoverPicker({ id, lines, imageId, onChange, error, disabled, onUploadingChange }: CoverPickerProps) {
  const { t, locale } = useI18n();
  const input = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  // A picture the browser could not show (removed from the server since).
  const [missing, setMissing] = useState<number | null>(null);
  const shown = imageId !== null && missing !== imageId ? imageId : null;
  const message = problem ?? (error ? t(error) : imageId !== null && missing === imageId ? t("errors.coverImageGone") : null);
  const describedBy = [`${id}-hint`, message ? `${id}-error` : null].filter(Boolean).join(" ");

  async function upload(file: File) {
    setProblem(null);
    const issue = checkFile(file, "image");
    if (issue) {
      setProblem(
        issue.problem === "size"
          ? t("errors.fileTooLarge", { name: file.name, size: formatBytes(MAX_IMAGE_BYTES, localeTag(locale)) })
          : t("errors.imageType", { name: file.name }),
      );
      return;
    }
    setUploading(true);
    onUploadingChange(true);
    try {
      const body = new FormData();
      // Large phone photos are made smaller first: the slide needs 2560 px at most.
      body.append("file", await prepareImage(file));
      const image = await api<PresentationImage>("/presentation-images", { method: "POST", body });
      onChange(image.id);
    } catch (failure) {
      const { message: key, params } = errorOf(failure);
      setProblem(t(key, { ...params, name: file.name }));
    } finally {
      setUploading(false);
      onUploadingChange(false);
      // Focus stays on the button, which was disabled while the picture was sent.
      window.setTimeout(() => document.getElementById(id)?.focus(), 0);
    }
  }

  function remove() {
    setProblem(null);
    onChange(null);
    window.setTimeout(() => document.getElementById(id)?.focus(), 0);
  }

  return (
    <div className="space-y-3">
      <div
        role="img"
        aria-label={t(shown !== null ? "presentations.coverPreviewPicture" : "presentations.coverPreviewPlain")}
        className="@container relative aspect-video w-full max-w-md overflow-hidden rounded-lg bg-[#002060] shadow-sm ring-1 ring-stone-300"
      >
        {shown !== null ? (
          <img
            src={coverImageUrl(shown)}
            alt=""
            className="absolute inset-0 size-full object-cover"
            onError={() => setMissing(shown)}
          />
        ) : null}
        {lines.length > 0 ? (
          // 80 pt on a 13.33 in wide slide, as in templates/thu_nam.py.
          <div
            className="absolute inset-0 flex flex-col items-center justify-center text-center text-[8.3cqw] leading-[1.15] font-bold text-[#ffff00]"
            style={{ fontFamily: "Arial, Helvetica, sans-serif" }}
          >
            {lines.map((line) => (
              <span key={line}>{line}</span>
            ))}
          </div>
        ) : null}
        {uploading ? (
          <div className="absolute inset-0 flex items-center justify-center bg-stone-950/40">
            <Spinner className="size-7 text-white" />
          </div>
        ) : null}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Button
          id={id}
          variant="secondary"
          size="sm"
          onClick={() => input.current?.click()}
          loading={uploading}
          disabled={disabled}
          aria-describedby={describedBy}
          aria-invalid={message ? true : undefined}
          icon={imageId !== null ? <RefreshCw className="size-4" aria-hidden /> : <ImagePlus className="size-4" aria-hidden />}
        >
          {t(imageId !== null ? "presentations.coverChange" : "presentations.coverChoose")}
        </Button>
        {imageId !== null ? (
          <Button variant="ghost" size="sm" onClick={remove} disabled={disabled || uploading} icon={<Trash2 className="size-4" aria-hidden />}>
            {t("presentations.coverRemove")}
          </Button>
        ) : null}
        <span role="status" className="text-sm text-stone-600 empty:hidden">
          {uploading ? t("presentations.coverUploading") : null}
        </span>
        <input
          ref={input}
          type="file"
          accept={IMAGE_ACCEPT}
          className="hidden"
          tabIndex={-1}
          aria-hidden
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void upload(file);
          }}
        />
      </div>
      <p id={`${id}-hint`} className="text-sm text-stone-600">
        {t("presentations.coverHelp", { size: formatBytes(MAX_IMAGE_BYTES, localeTag(locale)) })}
      </p>
      {message ? <FieldError id={`${id}-error`}>{message}</FieldError> : null}
    </div>
  );
}
