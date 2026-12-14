// The lyrics editor's model: a song's verses, chorus and singing order, as the editor
// changes them. Pure functions, so every change is easy to test (tests/lyrics.test.ts).
// The server checks everything again when saving (backend/thanhca/services/lyrics.py).

import type { LyricsBlock, LyricsInput, SongLyrics } from "@/api/types";

export const CHORUS_ID = "chorus";
export const DEFAULT_CHORUS_LABEL = "ĐK";

export type DraftSlide = { key: string; text: string };
/** A verse or the chorus. `id` is what the server stores; `key` only identifies it on screen. */
export type DraftBlock = { key: string; id: string; label: string; slides: DraftSlide[] };
export type SequenceItem = { key: string; blockId: string };
export type LyricsDraft = { chorus: DraftBlock | null; verses: DraftBlock[]; sequence: SequenceItem[] };

let counter = 0;
const newKey = () => `k${(counter += 1)}`;

const toSlides = (texts: string[]) => texts.map((text) => ({ key: newKey(), text }));
const toItems = (ids: string[]) => ids.map((blockId) => ({ key: newKey(), blockId }));
const toBlock = (block: LyricsBlock, id = block.id): DraftBlock => ({
  key: newKey(),
  id,
  label: block.label,
  slides: toSlides(block.slides),
});

export function draftFrom(lyrics: SongLyrics | null, sequence: string[] | null): LyricsDraft {
  return {
    chorus: lyrics?.chorus ? toBlock(lyrics.chorus, CHORUS_ID) : null,
    verses: (lyrics?.verses ?? []).map((verse) => toBlock(verse)),
    sequence: toItems(sequence ?? []),
  };
}

/** Where typing lyrics by hand starts: verse 1 with one empty slide. */
export function startDraft(): LyricsDraft {
  return draftFrom({ verses: [{ id: "verse_1", label: "1", slides: [""] }], chorus: null }, ["verse_1"]);
}

export function draftInput(draft: LyricsDraft): LyricsInput {
  const block = (item: DraftBlock): LyricsBlock => ({ id: item.id, label: item.label, slides: item.slides.map((slide) => slide.text) });
  return {
    lyrics: { verses: draft.verses.map(block), chorus: draft.chorus ? block(draft.chorus) : null },
    presentationSequence: draft.sequence.map((item) => item.blockId),
  };
}

/** The blocks in the order the editor shows them: the chorus first, then the verses. */
export function blocksOf(draft: LyricsDraft): DraftBlock[] {
  return draft.chorus ? [draft.chorus, ...draft.verses] : draft.verses;
}

export function isEmptyDraft(draft: LyricsDraft) {
  return blocksOf(draft).length === 0;
}

/** How a block is named in the order chips: its label ("1", "ĐK"), or its position if it has none. */
export function blockLabel(draft: LyricsDraft, blockId: string): string {
  if (blockId === CHORUS_ID) return draft.chorus?.label.trim() || DEFAULT_CHORUS_LABEL;
  const index = draft.verses.findIndex((verse) => verse.id === blockId);
  if (index < 0) return "?";
  return draft.verses[index].label.trim() || `#${index + 1}`;
}

/** The singing order as text, e.g. "ĐK, 1, ĐK, 2, ĐK". */
export function sequenceText(draft: LyricsDraft, ids = draft.sequence.map((item) => item.blockId)) {
  return ids.map((id) => blockLabel(draft, id)).join(", ");
}

export function nextVerseId(draft: LyricsDraft) {
  const numbers = draft.verses.map((verse) => Number(/^verse_(\d+)$/.exec(verse.id)?.[1] ?? 0));
  return `verse_${Math.max(0, ...numbers) + 1}`;
}

export function nextVerseLabel(draft: LyricsDraft) {
  const numbers = draft.verses.map((verse) => (/^\d+$/.test(verse.label.trim()) ? Number(verse.label.trim()) : 0));
  return String(Math.max(0, ...numbers) + 1);
}

/** The usual order: each verse followed by the chorus ("1, ĐK, 2, ĐK"), optionally starting with it. */
export function suggestedSequence(draft: LyricsDraft, startWithChorus: boolean): string[] {
  const chorus = draft.chorus ? [CHORUS_ID] : [];
  const ids = startWithChorus ? [...chorus] : [];
  for (const verse of draft.verses) ids.push(verse.id, ...chorus);
  return ids.length > 0 ? ids : chorus;
}

export function startsWithChorus(draft: LyricsDraft) {
  return draft.sequence[0]?.blockId === CHORUS_ID;
}

const sameIds = (a: string[], b: string[]) => a.length === b.length && a.every((id, index) => id === b[index]);
const sequenceIds = (draft: LyricsDraft) => draft.sequence.map((item) => item.blockId);

/** Blocks that are never sung: they are not in the order, so they would not be shown. */
export function notInSequence(draft: LyricsDraft): DraftBlock[] {
  const used = new Set(sequenceIds(draft));
  return blocksOf(draft).filter((block) => !used.has(block.id));
}

/** The order without a block. Where that leaves the same block twice in a row ("ĐK, ĐK"), once is kept. */
function withoutBlock(sequence: SequenceItem[], blockId: string): SequenceItem[] {
  const result: SequenceItem[] = [];
  let removed = false;
  for (const item of sequence) {
    if (item.blockId === blockId) {
      removed = true;
      continue;
    }
    if (removed && result.at(-1)?.blockId === item.blockId) {
      removed = false;
      continue;
    }
    result.push(item);
    removed = false;
  }
  return result;
}

const rename = (sequence: SequenceItem[], names: Record<string, string>) =>
  sequence.map((item) => (item.blockId in names ? { ...item, blockId: names[item.blockId] } : item));

// --- Blocks ---------------------------------------------------------------------------------

/**
 * A new verse at the end. If the order is the usual one (each verse followed by the chorus),
 * the new verse and the chorus are added to it; otherwise only the verse.
 */
export function addVerse(draft: LyricsDraft): LyricsDraft {
  const verse: DraftBlock = { key: newKey(), id: nextVerseId(draft), label: nextVerseLabel(draft), slides: toSlides([""]) };
  const usual = draft.chorus !== null && sameIds(sequenceIds(draft), suggestedSequence(draft, startsWithChorus(draft)));
  return {
    ...draft,
    verses: [...draft.verses, verse],
    sequence: [...draft.sequence, ...toItems(usual ? [verse.id, CHORUS_ID] : [verse.id])],
  };
}

export function removeBlock(draft: LyricsDraft, blockKey: string): LyricsDraft {
  if (draft.chorus?.key === blockKey) return { ...draft, chorus: null, sequence: withoutBlock(draft.sequence, CHORUS_ID) };
  const verse = draft.verses.find((item) => item.key === blockKey);
  if (!verse) return draft;
  return {
    ...draft,
    verses: draft.verses.filter((item) => item !== verse),
    sequence: withoutBlock(draft.sequence, verse.id),
  };
}

/** Adds the chorus. If the order lists only the verses, the chorus is sung after each of them. */
export function addChorus(draft: LyricsDraft): LyricsDraft {
  if (draft.chorus) return draft;
  const next: LyricsDraft = {
    ...draft,
    chorus: { key: newKey(), id: CHORUS_ID, label: DEFAULT_CHORUS_LABEL, slides: toSlides([""]) },
  };
  const versesOnly = sameIds(sequenceIds(draft), suggestedSequence(draft, false));
  return { ...next, sequence: versesOnly ? toItems(suggestedSequence(next, false)) : [...draft.sequence, ...toItems([CHORUS_ID])] };
}

/**
 * "Đổi thành ĐK": this verse's slides are the chorus. With a chorus already there, the two swap
 * their slides, and the order follows the slides: the song is sung in the same order as before,
 * only which part is the chorus changes (as when an import guessed the parts the wrong way round).
 */
export function makeChorus(draft: LyricsDraft, verseKey: string): LyricsDraft {
  const verse = draft.verses.find((item) => item.key === verseKey);
  if (!verse) return draft;
  const chorus = draft.chorus;
  if (!chorus) {
    return {
      chorus: { key: verse.key, id: CHORUS_ID, label: DEFAULT_CHORUS_LABEL, slides: verse.slides },
      verses: draft.verses.filter((item) => item !== verse),
      sequence: rename(draft.sequence, { [verse.id]: CHORUS_ID }),
    };
  }
  return {
    chorus: { ...chorus, slides: verse.slides },
    verses: draft.verses.map((item) => (item === verse ? { ...item, slides: chorus.slides } : item)),
    sequence: rename(draft.sequence, { [verse.id]: CHORUS_ID, [CHORUS_ID]: verse.id }),
  };
}

/** "Đổi thành lời": the chorus becomes the last verse. */
export function makeVerse(draft: LyricsDraft): LyricsDraft {
  const chorus = draft.chorus;
  if (!chorus) return draft;
  const id = nextVerseId(draft);
  return {
    chorus: null,
    verses: [...draft.verses, { key: chorus.key, id, label: nextVerseLabel(draft), slides: chorus.slides }],
    sequence: rename(draft.sequence, { [CHORUS_ID]: id }),
  };
}

/** Moves a verse up or down among the verses (the order they are shown and suggested in). */
export function moveVerse(draft: LyricsDraft, verseKey: string, direction: -1 | 1): LyricsDraft {
  const index = draft.verses.findIndex((verse) => verse.key === verseKey);
  const target = index + direction;
  if (index < 0 || target < 0 || target >= draft.verses.length) return draft;
  const verses = [...draft.verses];
  [verses[index], verses[target]] = [verses[target], verses[index]];
  return { ...draft, verses };
}

function updateBlock(draft: LyricsDraft, blockKey: string, update: (block: DraftBlock) => DraftBlock): LyricsDraft {
  if (draft.chorus?.key === blockKey) return { ...draft, chorus: update(draft.chorus) };
  return { ...draft, verses: draft.verses.map((verse) => (verse.key === blockKey ? update(verse) : verse)) };
}

export function setLabel(draft: LyricsDraft, blockKey: string, label: string): LyricsDraft {
  return updateBlock(draft, blockKey, (block) => ({ ...block, label }));
}

// --- Slides ---------------------------------------------------------------------------------

export function setSlideText(draft: LyricsDraft, blockKey: string, slideKey: string, text: string): LyricsDraft {
  return updateBlock(draft, blockKey, (block) => ({
    ...block,
    slides: block.slides.map((slide) => (slide.key === slideKey ? { ...slide, text } : slide)),
  }));
}

/** A new empty slide after the given one (or at the end); returns the draft and the new slide's key. */
export function addSlide(draft: LyricsDraft, blockKey: string, afterSlideKey: string | null = null) {
  const slide = { key: newKey(), text: "" };
  const next = updateBlock(draft, blockKey, (block) => {
    const index = afterSlideKey ? block.slides.findIndex((item) => item.key === afterSlideKey) : -1;
    const slides = [...block.slides];
    slides.splice(index < 0 ? slides.length : index + 1, 0, slide);
    return { ...block, slides };
  });
  return { draft: next, slideKey: slide.key };
}

export function removeSlide(draft: LyricsDraft, blockKey: string, slideKey: string): LyricsDraft {
  return updateBlock(draft, blockKey, (block) => ({ ...block, slides: block.slides.filter((slide) => slide.key !== slideKey) }));
}

function findSlide(draft: LyricsDraft, slideKey: string) {
  const blocks = blocksOf(draft);
  for (let blockIndex = 0; blockIndex < blocks.length; blockIndex += 1) {
    const slideIndex = blocks[blockIndex].slides.findIndex((slide) => slide.key === slideKey);
    if (slideIndex >= 0) return { blocks, blockIndex, slideIndex, slide: blocks[blockIndex].slides[slideIndex] };
  }
  return null;
}

/** Moves a slide into a block, before another slide of it (or at its end). Used by drag and drop. */
export function moveSlide(draft: LyricsDraft, slideKey: string, toBlockKey: string, beforeSlideKey: string | null): LyricsDraft {
  const found = findSlide(draft, slideKey);
  if (!found || beforeSlideKey === slideKey) return draft;
  const without = updateBlock(draft, found.blocks[found.blockIndex].key, (block) => ({
    ...block,
    slides: block.slides.filter((slide) => slide.key !== slideKey),
  }));
  return updateBlock(without, toBlockKey, (block) => {
    const index = beforeSlideKey ? block.slides.findIndex((slide) => slide.key === beforeSlideKey) : -1;
    const slides = [...block.slides];
    slides.splice(index < 0 ? slides.length : index, 0, found.slide);
    return { ...block, slides };
  });
}

/**
 * One step up or down. The first slide of a block moves up to the end of the block above it,
 * the last one down to the start of the block below: how a slide is moved to the previous or
 * next verse when an import cut the parts in the wrong place.
 */
export function shiftSlide(draft: LyricsDraft, slideKey: string, direction: -1 | 1): LyricsDraft {
  const found = findSlide(draft, slideKey);
  if (!found) return draft;
  const { blocks, blockIndex, slideIndex } = found;
  const block = blocks[blockIndex];
  if (direction === -1) {
    if (slideIndex > 0) return moveSlide(draft, slideKey, block.key, block.slides[slideIndex - 1].key);
    if (blockIndex === 0) return draft;
    return moveSlide(draft, slideKey, blocks[blockIndex - 1].key, null);
  }
  if (slideIndex < block.slides.length - 1) return moveSlide(draft, slideKey, block.key, block.slides[slideIndex + 2]?.key ?? null);
  if (blockIndex === blocks.length - 1) return draft;
  const below = blocks[blockIndex + 1];
  return moveSlide(draft, slideKey, below.key, below.slides[0]?.key ?? null);
}

/** Whether shiftSlide can move the slide: "within" its block, "across" into the next block, or not at all. */
export function shiftKind(draft: LyricsDraft, slideKey: string, direction: -1 | 1): "within" | "across" | null {
  const found = findSlide(draft, slideKey);
  if (!found) return null;
  const { blocks, blockIndex, slideIndex } = found;
  if (direction === -1) return slideIndex > 0 ? "within" : blockIndex > 0 ? "across" : null;
  return slideIndex < blocks[blockIndex].slides.length - 1 ? "within" : blockIndex < blocks.length - 1 ? "across" : null;
}

// --- Order ----------------------------------------------------------------------------------

export function setSequence(draft: LyricsDraft, ids: string[]): LyricsDraft {
  return { ...draft, sequence: toItems(ids) };
}

export function addToSequence(draft: LyricsDraft, blockId: string): LyricsDraft {
  return { ...draft, sequence: [...draft.sequence, ...toItems([blockId])] };
}

export function removeFromSequence(draft: LyricsDraft, itemKey: string): LyricsDraft {
  return { ...draft, sequence: draft.sequence.filter((item) => item.key !== itemKey) };
}

/** Moves an item of the order to a position (counted in the order without that item). */
export function moveInSequence(draft: LyricsDraft, itemKey: string, toIndex: number): LyricsDraft {
  const item = draft.sequence.find((entry) => entry.key === itemKey);
  if (!item) return draft;
  const sequence = draft.sequence.filter((entry) => entry !== item);
  sequence.splice(Math.max(0, Math.min(toIndex, sequence.length)), 0, item);
  return { ...draft, sequence };
}

/** The lyrics as they would be saved, to tell whether anything changed. */
export function draftSignature(draft: LyricsDraft) {
  return JSON.stringify(draftInput(draft));
}
