// The weekly "Tạo PowerPoint" form: its fields (always in the order of the Mass), the deck to make
// (Thứ Năm or Chúa Nhật, its file name and first-slide picture), its drafts and the files generated
// from it. The server checks the input again and builds the decks.

import type {
  GenerateInput,
  Generation,
  GenerationBatch,
  PresentationDraft,
  PresentationType,
  PresentationWarning,
  SnapshotSong,
  SongListItem,
  SongLyrics,
  SongRef,
  SongSection,
  SongSequences,
  WeeklyInput,
  WeeklyPresentation,
} from "@/api/types";
import type { MessageKey, Translate } from "@/lib/i18n/config";

export const PRESENTATION_TYPES: PresentationType[] = ["THU_NAM", "CN"];

/** The name each deck gets unless the admin types another (the templates' file_name on the server). */
export const DEFAULT_FILE_NAMES: Record<PresentationType, string> = { THU_NAM: "THỨ 5", CN: "CN" };

/** The text on the first slide of the Thursday deck (templates/thu_nam.py); the Sunday one has none. */
export const COVER_LINES: Record<PresentationType, string[]> = { THU_NAM: ["THỨ NĂM TUẦN …", "MÙA …", "NĂM …"], CN: [] };

export const MAX_FILE_NAME_LENGTH = 100;

/** The form saves a draft on its own after this long without anything typed, clicked or scrolled. */
export const IDLE_SAVE_MS = 3 * 60 * 1000;

/** The rows of the form, in liturgical order: four songs, plus Đáp ca and Alleluia typed each week. */
export const WEEKLY_ROWS = ["nhapLe", "dapCa", "alleluia", "dangLe", "hiepLe", "ketLe"] as const;
export type WeeklyRow = (typeof WEEKLY_ROWS)[number];

export const SONG_SECTIONS: SongSection[] = ["nhapLe", "dangLe", "hiepLe", "ketLe"];

export function isSongSection(row: WeeklyRow): row is SongSection {
  return (SONG_SECTIONS as string[]).includes(row);
}

/** How many songs a section can have: several only at Hiệp Lễ (MAX_HIEP_LE_SONGS on the server). */
export const MAX_SONGS: Record<SongSection, number> = { nhapLe: 1, dangLe: 1, hiepLe: 5, ketLe: 1 };

/**
 * One song place of the form; the key keeps its search box in place when places are moved.
 * `sequence`: the verses and choruses in the order sung this week, null for the song's own order.
 */
export type SongSlot = { key: string; song: SongRef | null; sequence: string[] | null };

let slotCount = 0;

export function songSlot(song: SongRef | null = null, sequence: string[] | null = null): SongSlot {
  slotCount += 1;
  return { key: `song-${slotCount}`, song, sequence };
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
  const slots = (section: SongSection, songs: SongRef[]) => {
    const sequences = presentation.sequences?.[section] ?? [];
    return songs.length > 0 ? songs.map((song, index) => songSlot(song, sequences[index] ?? null)) : [songSlot()];
  };
  const one = (section: SongSection, song: SongRef | null) => slots(section, song ? [song] : []);
  return {
    songs: {
      nhapLe: one("nhapLe", presentation.nhapLe),
      dangLe: one("dangLe", presentation.dangLe),
      hiepLe: slots("hiepLe", presentation.hiepLe),
      ketLe: one("ketLe", presentation.ketLe),
    },
    dapCaTitle: presentation.dapCaTitle,
    dapCaText: presentation.dapCaText,
    alleluiaText: presentation.alleluiaText,
  };
}

export function weeklyInput(values: WeeklyValues): WeeklyInput {
  const first = (section: SongSection) => values.songs[section][0]?.song?.id ?? null;
  // Aligned with the places of each section, as the songs are sent.
  const orders = (section: SongSection) => values.songs[section].map((slot) => (slot.song ? slot.sequence : null));
  return {
    nhapLe: first("nhapLe"),
    dapCaTitle: values.dapCaTitle,
    dapCaText: values.dapCaText,
    alleluiaText: values.alleluiaText,
    dangLe: first("dangLe"),
    hiepLe: values.songs.hiepLe.map((slot) => slot.song?.id ?? null),
    ketLe: first("ketLe"),
    sequences: Object.fromEntries(SONG_SECTIONS.map((section) => [section, orders(section)])) as SongSequences,
  };
}

/** The ids of the songs chosen in a section, in order (empty places left out). */
export function chosenIds(slots: SongSlot[]): number[] {
  return slots.flatMap((slot) => (slot.song ? [slot.song.id] : []));
}

/** The songs chosen in a section with their order this week, to compare two inputs. */
function chosenSongs(slots: SongSlot[]): string {
  return JSON.stringify(slots.flatMap((slot) => (slot.song ? [[slot.song.id, slot.sequence]] : [])));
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
  const rows = WEEKLY_ROWS.flatMap((row) => {
    if (isSongSection(row)) return values.songs[row].map((_, index) => songField(row, index));
    return row === "dapCa" ? ["dapCaTitle", "dapCaText"] : ["alleluiaText"];
  });
  return [...rows, "presentationType", "fileName", "coverImageId"];
}

/** The deck one click makes: which day, the file name (without ".pptx") and the first slide's picture. */
export type DeckSettings = { type: PresentationType; fileName: string; coverImageId: number | null };

export function fileStem(name: string) {
  return name.replace(/\.pptx$/i, "");
}

/** The settings a file was made with (to make it again). */
export function settingsOf(file: Generation): DeckSettings {
  return { type: file.presentationType, fileName: fileStem(file.fileName), coverImageId: file.coverImageId };
}

/**
 * The deck the week was last made or saved with, so the form opens as it was left (for a week saved
 * before drafts, its last file); Thứ Năm for a new week.
 */
export function deckSettingsFrom(presentation: WeeklyPresentation | null): DeckSettings {
  const type = presentation?.presentationType;
  if (presentation && type) {
    return { type, fileName: presentation.fileName ?? DEFAULT_FILE_NAMES[type], coverImageId: presentation.coverImageId };
  }
  const last = presentation?.generations[0];
  return last ? settingsOf(last) : { type: "THU_NAM", fileName: DEFAULT_FILE_NAMES.THU_NAM, coverImageId: null };
}

/** The name the admin typed, or "" for a usual name (it follows the day chosen). */
function typedName(settings: DeckSettings) {
  const name = settings.fileName.trim();
  return (Object.values(DEFAULT_FILE_NAMES) as string[]).includes(name) ? "" : name;
}

/** Another day chosen: the file name follows it, unless the admin typed a name of their own. */
export function withType(settings: DeckSettings, type: PresentationType): DeckSettings {
  return { ...settings, type, fileName: typedName(settings) ? settings.fileName : DEFAULT_FILE_NAMES[type] };
}

/** Settings the admin changed but has not used yet: a picture chosen, a name typed. */
export function settingsChanged(settings: DeckSettings, saved: DeckSettings) {
  return settings.coverImageId !== saved.coverImageId || typedName(settings) !== typedName(saved);
}

/**
 * Whether the form holds work the saved week does not have: input, or the deck set up. A new week
 * needs something chosen or typed, a picture or a name of its own (not only the other day).
 */
export function unsavedWork(values: WeeklyValues, settings: DeckSettings, presentation: WeeklyPresentation | null) {
  if (!presentation) return hasInput(values) || settingsChanged(settings, deckSettingsFrom(null));
  const saved = deckSettingsFrom(presentation);
  return !sameInput(values, presentation) || settings.type !== saved.type || settingsChanged(settings, saved);
}

/** A week whose input, as saved, has no file made from it yet (listed under "Bản nháp"). */
export function isDraft(presentation: Pick<WeeklyPresentation, "generations">) {
  return !presentation.generations.some((file) => file.current && file.status === "succeeded");
}

/** The file name typed for a draft, shown in the list; null for the usual name of a day. */
export function draftName(draft: Pick<PresentationDraft, "fileName">) {
  const name = draft.fileName?.trim() ?? "";
  return name && !(Object.values(DEFAULT_FILE_NAMES) as string[]).includes(name) ? name : null;
}

/** The body of "Tạo PowerPoint", and of "Lưu nháp", which sends the same. */
export function generateInput(values: WeeklyValues, settings: DeckSettings, presentationId: number | null): GenerateInput {
  return {
    ...weeklyInput(values),
    presentationId,
    presentationType: settings.type,
    fileName: settings.fileName.trim(),
    coverImageId: settings.coverImageId,
  };
}

export function coverImageUrl(id: number) {
  return `/api/presentation-images/${id}`;
}

/** The list with one item moved from one position to another. */
export function moveItem<T>(items: T[], from: number, to: number): T[] {
  if (from === to || to < 0 || to >= items.length) return items;
  const next = [...items];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

// --- The order a song is sung in this week ("Thứ tự hát") ------------------------------------

/** A verse or the chorus of a chosen song, as the order of the week shows it. */
export type OrderBlock = { id: string; label: string; chorus: boolean; slides: string[] };

/** The song's verses in order, then its chorus. A verse without a label is named by its position. */
export function orderBlocks(lyrics: SongLyrics | null): OrderBlock[] {
  if (!lyrics) return [];
  const verses = lyrics.verses.map((verse, index) => ({
    id: verse.id,
    label: verse.label.trim() || `#${index + 1}`,
    chorus: false,
    slides: verse.slides,
  }));
  const chorus = lyrics.chorus ? [{ id: lyrics.chorus.id, label: lyrics.chorus.label.trim() || "ĐK", chorus: true, slides: lyrics.chorus.slides }] : [];
  return [...verses, ...chorus];
}

/** The order the song is sung in this week: the one chosen, without verses it no longer has, or its own. */
export function songOrder(sequence: string[] | null, blocks: OrderBlock[], own: string[]): string[] {
  if (sequence === null) return own;
  const ids = new Set(blocks.map((block) => block.id));
  return sequence.filter((id) => ids.has(id));
}

/** The order to keep for the week: null when it is the song's own, so later changes to the song apply. */
export function chosenOrder(order: string[], own: string[]): string[] | null {
  return order.join() === own.join() ? null : order;
}

/** The order as text, e.g. "1, ĐK, 2, ĐK". */
export function orderText(order: string[], blocks: OrderBlock[]): string {
  return order.map((id) => blocks.find((block) => block.id === id)?.label ?? "?").join(", ");
}

/** How many slides the order shows (each verse or chorus shows all its slides). */
export function orderSlideCount(order: string[], blocks: OrderBlock[]): number {
  return order.reduce((sum, id) => sum + (blocks.find((block) => block.id === id)?.slides.length ?? 0), 0);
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

// --- The Alleluia slide ------------------------------------------------------------------------

/** Added around the verse typed (alleluia_opening / alleluia_closing of the templates on the server). */
export const ALLELUIA_OPENING = "Alleluia! Alleluia!";
export const ALLELUIA_CLOSING = "Alleluia!";

// The word, with or without an accent, as in render.py and content.py on the server.
const ALLELUIA_WORD = String.raw`(?<![\p{L}\p{N}_])allel[uú]ia(?![\p{L}\p{N}_])`;
const ALLELUIA_AT_START = new RegExp(String.raw`^(?:\s*${ALLELUIA_WORD}[\s!.,;:]*)+`, "iu");
const ALLELUIA_AT_END = new RegExp(String.raw`(?:[\s,;:]*${ALLELUIA_WORD}[!.]*)+\s*$`, "iu");
const ALLELUIA_HIGHLIGHT = new RegExp(String.raw`${ALLELUIA_WORD}[!.]*`, "giu");

/**
 * The text of the Alleluia slide (framed_alleluia on the server): the verse typed between
 * "Alleluia! Alleluia!" and "Alleluia!". Alleluias typed at either end are not repeated.
 */
export function framedAlleluia(text: string): string {
  const verse = normalized(text).replace(ALLELUIA_AT_START, "").replace(ALLELUIA_AT_END, "").trim();
  return [ALLELUIA_OPENING, verse, ALLELUIA_CLOSING].filter(Boolean).join(" ");
}

/** One line of the Alleluia slide in parts, the word "Alleluia" (highlighted in yellow) apart. */
export function alleluiaParts(line: string): { text: string; alleluia: boolean }[] {
  const parts: { text: string; alleluia: boolean }[] = [];
  let position = 0;
  for (const match of line.matchAll(ALLELUIA_HIGHLIGHT)) {
    if (match.index > position) parts.push({ text: line.slice(position, match.index), alleluia: false });
    parts.push({ text: match[0], alleluia: true });
    position = match.index + match[0].length;
  }
  if (position < line.length) parts.push({ text: line.slice(position), alleluia: false });
  return parts;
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
    SONG_SECTIONS.every((section) => chosenSongs(values.songs[section]) === chosenSongs(saved.songs[section])) &&
    normalized(values.dapCaTitle).replace(/\n/g, " ") === normalized(saved.dapCaTitle) &&
    normalized(values.dapCaText) === normalized(saved.dapCaText) &&
    normalized(values.alleluiaText) === normalized(saved.alleluiaText)
  );
}

/** The newest file of each deck, Thursday first. */
export function latestFiles(presentation: WeeklyPresentation): Generation[] {
  return PRESENTATION_TYPES.flatMap((type) => presentation.generations.find((item) => item.presentationType === type) ?? []);
}

export function fileUrl(file: Pick<Generation, "presentationId" | "id">) {
  return `/api/presentations/${file.presentationId}/files/${file.id}`;
}

/** Which deck a click made; files made before one deck per click may have both. */
export function batchKind(batch: Pick<GenerationBatch, "generations">): PresentationType | "both" {
  const types = new Set(batch.generations.map((item) => item.presentationType));
  return types.size > 1 ? "both" : (batch.generations[0]?.presentationType ?? "THU_NAM");
}

/** A warning from the server, in the member's language. */
export function warningText(t: Translate, warning: PresentationWarning) {
  return t(warning.key as MessageKey, warning.params);
}
