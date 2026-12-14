// The weekly "Tạo PowerPoint" form: its fields (always in the order of the Mass) and the files
// generated from it. The server checks the input again and builds the decks.

import type {
  Generation,
  GenerationBatch,
  PresentationType,
  PresentationWarning,
  SongListItem,
  SongRef,
  SongSection,
  WeeklyInput,
  WeeklyPresentation,
} from "@/api/types";
import type { MessageKey, Translate } from "@/lib/i18n/config";

export const PRESENTATION_TYPES: PresentationType[] = ["THU_NAM", "CN"];

/** The rows of the form, in liturgical order: four songs, plus Đáp ca and Alleluia typed each week. */
export const WEEKLY_ROWS = ["nhapLe", "dapCa", "alleluia", "dangLe", "hiepLe", "ketLe"] as const;
export type WeeklyRow = (typeof WEEKLY_ROWS)[number];

export const SONG_SECTIONS: SongSection[] = ["nhapLe", "dangLe", "hiepLe", "ketLe"];

export function isSongSection(row: WeeklyRow): row is SongSection {
  return (SONG_SECTIONS as string[]).includes(row);
}

export type WeeklyValues = {
  songs: Record<SongSection, SongRef | null>;
  dapCaTitle: string;
  dapCaText: string;
  alleluiaText: string;
};

export function emptyValues(): WeeklyValues {
  return { songs: { nhapLe: null, dangLe: null, hiepLe: null, ketLe: null }, dapCaTitle: "", dapCaText: "", alleluiaText: "" };
}

export function valuesFrom(presentation: WeeklyPresentation): WeeklyValues {
  return {
    songs: {
      nhapLe: presentation.nhapLe,
      dangLe: presentation.dangLe,
      hiepLe: presentation.hiepLe,
      ketLe: presentation.ketLe,
    },
    dapCaTitle: presentation.dapCaTitle,
    dapCaText: presentation.dapCaText,
    alleluiaText: presentation.alleluiaText,
  };
}

export function weeklyInput(values: WeeklyValues): WeeklyInput {
  return {
    nhapLe: values.songs.nhapLe?.id ?? null,
    dapCaTitle: values.dapCaTitle,
    dapCaText: values.dapCaText,
    alleluiaText: values.alleluiaText,
    dangLe: values.songs.dangLe?.id ?? null,
    hiepLe: values.songs.hiepLe?.id ?? null,
    ketLe: values.songs.ketLe?.id ?? null,
  };
}

export function songRef(song: Pick<SongListItem, "id" | "title" | "location" | "composer" | "hasLyrics">): SongRef {
  return { id: song.id, title: song.title, location: song.location, composer: song.composer, hasLyrics: song.hasLyrics };
}

const INVISIBLE = /[\u200b-\u200d\u2060\ufeff]/g;
const SPACES = /[ \t\u00a0\u2007\u202f]+/g;

/**
 * Text as the server keeps it (clean_lyrics in thanhca/text.py: spaces cleaned, line breaks kept,
 * one empty line at most), to compare what is typed with what was saved.
 */
export function normalized(text: string) {
  return text
    .normalize("NFC")
    .replace(/\u00d0/g, "\u0110")
    .replace(/\u00f0/g, "\u0111")
    .replace(/[\v\u2028\u2029]/g, "\n")
    .replace(INVISIBLE, "")
    .replace(/\r\n?/g, "\n")
    .split("\n")
    .map((line) => line.replace(SPACES, " ").trim())
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

/** Something was chosen or typed (a new week then has input to lose). */
export function hasInput(values: WeeklyValues) {
  return (
    SONG_SECTIONS.some((section) => values.songs[section] !== null) ||
    [values.dapCaTitle, values.dapCaText, values.alleluiaText].some((text) => normalized(text) !== "")
  );
}

/** Whether the form still holds the saved input (so the files shown were made from it). */
export function sameInput(values: WeeklyValues, presentation: WeeklyPresentation) {
  const saved = valuesFrom(presentation);
  return (
    SONG_SECTIONS.every((section) => (values.songs[section]?.id ?? null) === (saved.songs[section]?.id ?? null)) &&
    normalized(values.dapCaTitle).replace(/\n/g, " ") === normalized(saved.dapCaTitle) &&
    normalized(values.dapCaText) === normalized(saved.dapCaText) &&
    normalized(values.alleluiaText) === normalized(saved.alleluiaText)
  );
}

/** The newest file of each deck, Thursday first. */
export function latestFiles(presentation: WeeklyPresentation): Generation[] {
  return PRESENTATION_TYPES.flatMap((type) => presentation.generations.find((item) => item.presentationType === type) ?? []);
}

/** Both decks exist for the input as it is now: "Tải cả 2" can download them together. */
export function bothReady(presentation: WeeklyPresentation) {
  const files = latestFiles(presentation);
  return files.length === 2 && files.every((file) => file.status === "succeeded" && file.current);
}

export function fileUrl(file: Pick<Generation, "presentationId" | "id">) {
  return `/api/presentations/${file.presentationId}/files/${file.id}`;
}

export function zipUrl(presentationId: number) {
  return `/api/presentations/${presentationId}/download`;
}

/** Which decks a click made: one of them, or both ("Tạo cả 2"). */
export function batchKind(batch: Pick<GenerationBatch, "generations">): PresentationType | "both" {
  const types = new Set(batch.generations.map((item) => item.presentationType));
  return types.size > 1 ? "both" : (batch.generations[0]?.presentationType ?? "THU_NAM");
}

/** A warning from the server, in the member's language. */
export function warningText(t: Translate, warning: PresentationWarning) {
  return t(warning.key as MessageKey, warning.params);
}
