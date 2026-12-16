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
  SongRef,
  SongSection,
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
