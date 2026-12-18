// Shapes of the API's JSON (see backend/thanhca/schemas.py, or /api/docs on a running server).

import type { Locale } from "@/lib/i18n/config";
import type { SortOption } from "@/lib/library";

export type Role = "admin" | "member";

export type SessionUser = {
  id: number;
  username: string;
  displayName: string;
  role: Role;
  isAdmin: boolean;
};

export type AppConfig = { appName: string; defaultLocale: Locale; timeZone: string };

export type SessionData = {
  config: AppConfig;
  user: SessionUser | null;
  /** Set in the browser when the server ended the session (shown on the sign-in page). */
  expired?: boolean;
};

export type Category = {
  id: number;
  name: string;
  code: string;
  binderCount: number;
  sortOrder: number;
  songCount: number;
  maxBinderUsed: number | null;
};

export type SongListItem = {
  id: number;
  songNumber: number | null;
  title: string;
  composer: string | null;
  firstSentence: string | null;
  categoryId: number;
  categoryName: string;
  categoryCode: string;
  binderNumber: number;
  pageNumber: number;
  location: string;
  createdAt: string;
  updatedAt: string;
  hasPdf: boolean;
  imageCount: number;
  /** The song has presentation lyrics ("✓ Có dữ liệu trình chiếu"). */
  hasLyrics: boolean;
};

export type SongPage = { items: SongListItem[]; total: number; page: number; pageSize: number };

export type SongSearch = {
  q?: string;
  category?: number | null;
  binder?: number | null;
  sort?: SortOption;
  page?: number;
  pageSize?: number;
};

export type Attachment = {
  id: number;
  fileType: "pdf" | "image";
  fileName: string;
  mimeType: string;
  sizeBytes: number;
  displayOrder: number;
  createdAt: string;
};

export type SongDetail = {
  id: number;
  songNumber: number | null;
  title: string;
  composer: string | null;
  firstSentence: string | null;
  notes: string | null;
  binderNumber: number;
  pageNumber: number;
  location: string;
  createdAt: string;
  updatedAt: string;
  createdByName: string | null;
  updatedByName: string | null;
  category: { id: number; name: string; code: string; binderCount: number };
  pdf: Attachment | null;
  images: Attachment[];
  hasLyrics: boolean;
  lyrics: SongLyrics | null;
  presentationSequence: string[] | null;
};

export type SongInput = {
  categoryId: number | null;
  binderNumber: number | null;
  pageNumber: number | null;
  songNumber: number | string | null;
  title: string;
  composer: string;
  firstSentence: string;
  notes: string;
};

export type LocationCheck = { takenBy: { id: number; title: string } | null; nextFreePage: number };

export type Upload = { id: number; fileType: "pdf" | "image"; fileName: string; mimeType: string; sizeBytes: number };

export type FileChanges = {
  /** The complete, ordered list of images to keep ({id}) or add ({uploadId}); null leaves images as they are. */
  images: ({ id: number } | { uploadId: number })[] | null;
  removeImageIds: number[];
  /** null = unchanged, {remove: true}, or a finished PDF upload. */
  pdf: { remove: true } | { uploadId: number } | null;
};

export type AuditEntry = {
  id: number;
  createdAt: string;
  actorName: string | null;
  action: string;
  entityType: string;
  songId: number | null;
  summary: string | null;
  details: Record<string, unknown>;
  songExists: boolean;
};

export type AuditPage = { items: AuditEntry[]; total: number; page: number; pageSize: number };

export type LibraryStats = {
  totalSongs: number;
  totalCategories: number;
  songsWithPdf: number;
  songsWithoutPdf: number;
  songsWithImages: number;
};

export type ManagedUser = {
  id: number;
  username: string;
  displayName: string;
  role: Role;
  isActive: boolean;
  lastSignInAt: string | null;
  createdAt: string;
};

// --- Presentation lyrics (docs/PRESENTATIONS.md) ---------------------------------------------

/** A verse or the chorus: its label ("1", "ĐK") and the text of each of its slides. */
export type LyricsBlock = { id: string; label: string; slides: string[] };

export type SongLyrics = { verses: LyricsBlock[]; chorus: LyricsBlock | null };

export type LyricsInput = { lyrics: SongLyrics; presentationSequence: string[] };

/** How one slide will come out in the weekly decks: its font size, and parts > 1 if it will be split. */
export type SlideFit = { blockId: string; index: number; size: number; parts: number };

export type LyricsFit = { preferredSize: number; minimumSize: number; slides: SlideFit[] };

/** A warning with a translation key, e.g. {key: "warnings.slideSplit", params: {count: 2}}. */
export type PresentationWarning = { key: string; params: Record<string, string | number> };

export type ImportSourceSlide = {
  number: number;
  text: string;
  label: string | null;
  role: "lyrics" | "title";
  blockId: string | null;
};

export type ImportSegment = {
  index: number;
  section: string | null;
  title: string | null;
  firstSlide: number;
  lastSlide: number;
  lyrics: SongLyrics;
  presentationSequence: string[];
  slides: ImportSourceSlide[];
  warnings: PresentationWarning[];
};

export type PresentationImport = {
  fileName: string;
  slideCount: number;
  segments: ImportSegment[];
  suggestedSegment: number;
  warnings: PresentationWarning[];
};

// --- Weekly PowerPoint decks ------------------------------------------------------------------

export type PresentationType = "THU_NAM" | "CN";

/** The seasons by the code used in the choir's file names (SEASONS in presentation/liturgy.py). */
export type Season = "MV" | "GS" | "MC" | "PS" | "TN";

/** The year of the liturgical cycle. */
export type LiturgicalYear = "A" | "B" | "C";

/**
 * The week of the liturgical year a deck is for, each part optional: the week number (1–34), the
 * year and the season. They make the usual file name ("Thứ Năm 1B MV") and the Thursday title.
 */
export type LiturgicalWeekFields = {
  weekNumber: number | null;
  liturgicalYear: LiturgicalYear | null;
  season: Season | null;
};

export type SongSection = "nhapLe" | "dangLe" | "hiepLe" | "ketLe";

export type SongRef = { id: number; title: string; location: string; composer: string | null; hasLyrics: boolean };

/**
 * The verses and choruses of each song sung in an order of its own this week ("Thứ tự hát"), as
 * block ids ("verse_1", "chorus"), by section and in the order of the section's songs; null: the
 * song's own order.
 */
export type SongSequences = Record<SongSection, (string[] | null)[]>;

export type WeeklyInput = {
  nhapLe: number | null;
  dapCaTitle: string;
  dapCaText: string;
  alleluiaText: string;
  dangLe: number | null;
  /** In the order they are sung; null for a place still to choose (reported by the server). */
  hiepLe: (number | null)[];
  ketLe: number | null;
  /** Aligned with the places sent (nhapLe is one place, hiepLe each of its places). */
  sequences: SongSequences;
};

/**
 * One click on "Tạo PowerPoint": the week's input and the one deck to build from it. "Lưu nháp"
 * sends the same, and the server keeps it as it is (empty places left out, nothing built).
 */
export type GenerateInput = WeeklyInput &
  LiturgicalWeekFields & {
    presentationId: number | null;
    presentationType: PresentationType;
    /** Without ".pptx"; empty for the deck's usual name: the day and the week ("Thứ Năm 1B MV"). */
    fileName: string;
    /** A picture uploaded to /api/presentation-images, as the first slide's background. */
    coverImageId: number | null;
  };

/** A picture for the first slide, already cropped to 16:9 by the server. */
export type PresentationImage = { id: number; fileName: string; width: number; height: number; sizeBytes: number };

export type Generation = {
  id: number;
  presentationId: number;
  batch: string;
  presentationType: PresentationType;
  templateVersion: string;
  revision: number;
  status: "succeeded" | "failed";
  fileName: string;
  sizeBytes: number | null;
  slideCount: number | null;
  warnings: PresentationWarning[];
  errorMessage: string | null;
  /** The first slide's background picture, if one was chosen. */
  coverImageId: number | null;
  createdAt: string;
  createdByName: string | null;
  /** Built from the week's input as it is now. */
  current: boolean;
};

export type WeeklyPresentation = LiturgicalWeekFields & {
  id: number;
  revision: number;
  nhapLe: SongRef | null;
  dapCaTitle: string;
  dapCaText: string;
  alleluiaText: string;
  dangLe: SongRef | null;
  /** In the order they are sung. */
  hiepLe: SongRef[];
  ketLe: SongRef | null;
  /** Aligned with the songs above (a section without a song has an empty list). */
  sequences: SongSequences;
  createdAt: string;
  updatedAt: string;
  createdByName: string | null;
  updatedByName: string | null;
  /**
   * The deck last made or saved with the draft: the day, the file name (without ".pptx"; null for
   * the usual name) and the first slide's picture. Null for weeks saved before drafts. The week
   * of the liturgical year (above) is kept with them.
   */
  presentationType: PresentationType | null;
  fileName: string | null;
  coverImageId: number | null;
  /** Newest first. */
  generations: Generation[];
};

/** A week whose input, as saved, has no PowerPoint file yet (or changed since its files). */
export type PresentationDraft = LiturgicalWeekFields & {
  id: number;
  updatedAt: string;
  updatedByName: string | null;
  presentationType: PresentationType | null;
  fileName: string | null;
  /** The titles of the songs chosen so far, in the order of the Mass. */
  songs: string[];
  /** Files were made from an earlier version of the input. */
  hasFiles: boolean;
};

/** Most recently saved first: at most 20 of `total`. */
export type PresentationDrafts = { items: PresentationDraft[]; total: number };

/** `sequence`: the verses and choruses in the order sung that week, when not the song's own. */
export type SnapshotSong = { id: number; title: string; location: string; sequence?: string[] };

/**
 * What a batch of files was built from (kept as it was, even if the songs change later). Each
 * section is a list in the order sung; files made before several Hiệp Lễ songs have one object.
 */
export type GenerationInputs = {
  songs?: Partial<Record<SongSection, SnapshotSong | SnapshotSong[]>>;
  dapCaTitle?: string;
  dapCaText?: string;
  alleluiaText?: string;
  /** The week of the liturgical year, as in the file names ("1B MV"), when one was given. */
  week?: string;
};

/** The files of one click ("Tạo slide thứ 5", "Tạo slide CN" or "Tạo cả 2"). */
export type GenerationBatch = {
  batch: string;
  presentationId: number;
  createdAt: string;
  createdByName: string | null;
  inputs: GenerationInputs;
  generations: Generation[];
};

export type GenerationHistory = { items: GenerationBatch[]; total: number; page: number; pageSize: number };
