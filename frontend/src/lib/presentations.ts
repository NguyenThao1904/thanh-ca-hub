// The weekly "Tạo PowerPoint" form: its fields (always in the order of the Mass) and the files
// generated from it. The server checks the input again and builds the decks.

import type {
  Generation,
  GenerationBatch,
  PresentationType,
  PresentationWarning,
  SnapshotSong,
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

/** How many songs a section can have: several only at Hiệp Lễ (MAX_HIEP_LE_SONGS on the server). */
export const MAX_SONGS: Record<SongSection, number> = { nhapLe: 1, dangLe: 1, hiepLe: 5, ketLe: 1 };

/** One song place of the form; the key keeps its search box in place when places are moved. */
export type SongSlot = { key: string; song: SongRef | null };

let slotCount = 0;

export function songSlot(song: SongRef | null = null): SongSlot {
  slotCount += 1;
  return { key: `song-${slotCount}`, song };
}

export type WeeklyValues = {
  /** The places of each section in the order sung: always at least one, empty or not. */
  songs: Record<SongSection, SongSlot[]>;
  dapCaTitle: string;
  dapCaText: string;
  alleluiaText: string;
};

export function emptyValues(): WeeklyValues {
  return {
    songs: { nhapLe: [songSlot()], dangLe: [songSlot()], hiepLe: [songSlot()], ketLe: [songSlot()] },
    dapCaTitle: "",
    dapCaText: "",
    alleluiaText: "",
  };
}

export function valuesFrom(presentation: WeeklyPresentation): WeeklyValues {
  const slots = (songs: SongRef[]) => (songs.length > 0 ? songs.map((song) => songSlot(song)) : [songSlot()]);
  const one = (song: SongRef | null) => slots(song ? [song] : []);
  return {
    songs: {
      nhapLe: one(presentation.nhapLe),
      dangLe: one(presentation.dangLe),
      hiepLe: slots(presentation.hiepLe),
      ketLe: one(presentation.ketLe),
    },
    dapCaTitle: presentation.dapCaTitle,
    dapCaText: presentation.dapCaText,
    alleluiaText: presentation.alleluiaText,
  };
}

export function weeklyInput(values: WeeklyValues): WeeklyInput {
  const first = (section: SongSection) => values.songs[section][0]?.song?.id ?? null;
  return {
    nhapLe: first("nhapLe"),
    dapCaTitle: values.dapCaTitle,
    dapCaText: values.dapCaText,
    alleluiaText: values.alleluiaText,
    dangLe: first("dangLe"),
    hiepLe: values.songs.hiepLe.map((slot) => slot.song?.id ?? null),
    ketLe: first("ketLe"),
  };
}

/** The ids of the songs chosen in a section, in order (empty places left out). */
export function chosenIds(slots: SongSlot[]): number[] {
  return slots.flatMap((slot) => (slot.song ? [slot.song.id] : []));
}

/** The field of a song place, as in the server's messages: "hiepLe", then "hiepLe.1", "hiepLe.2". */
export function songField(section: SongSection, index: number) {
  return index === 0 ? section : `${section}.${index}`;
}

/** The id of the element of a field on the page ("hiepLe.1" is #weekly-hiepLe-1). */
export function fieldElementId(field: string) {
  return `weekly-${field.replace(/\./g, "-")}`;
}

/** Every field of the form in the order shown (to focus the first one the server complains about). */
export function fieldOrder(values: WeeklyValues): string[] {
  return WEEKLY_ROWS.flatMap((row) => {
    if (isSongSection(row)) return values.songs[row].map((_, index) => songField(row, index));
    return row === "dapCa" ? ["dapCaTitle", "dapCaText"] : ["alleluiaText"];
  });
}

/** The list with one item moved from one position to another. */
export function moveItem<T>(items: T[], from: number, to: number): T[] {
  if (from === to || to < 0 || to >= items.length) return items;
  const next = [...items];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

/** The songs a batch of files was built from, per section in order (old batches have one per section). */
export function snapshotSongs(inputs: GenerationBatch["inputs"], section: SongSection): SnapshotSong[] {
  const value = inputs.songs?.[section];
  if (!value) return [];
  return Array.isArray(value) ? value : [value];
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
    SONG_SECTIONS.some((section) => chosenIds(values.songs[section]).length > 0) ||
    [values.dapCaTitle, values.dapCaText, values.alleluiaText].some((text) => normalized(text) !== "")
  );
}

/** Whether the form still holds the saved input (so the files shown were made from it). */
export function sameInput(values: WeeklyValues, presentation: WeeklyPresentation) {
  const saved = valuesFrom(presentation);
  return (
    SONG_SECTIONS.every((section) => chosenIds(values.songs[section]).join() === chosenIds(saved.songs[section]).join()) &&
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
