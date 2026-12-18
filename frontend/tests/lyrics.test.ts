import { describe, expect, it } from "vitest";
import type { Generation, WeeklyPresentation } from "@/api/types";
import { createTranslator } from "@/lib/i18n/config";
import {
  addChorus,
  addSlide,
  addVerse,
  blocksOf,
  draftFrom,
  draftInput,
  makeChorus,
  makeVerse,
  moveInSequence,
  moveSlide,
  notInSequence,
  removeBlock,
  sequenceText,
  shiftKind,
  shiftSlide,
  startDraft,
  suggestedSequence,
  type LyricsDraft,
} from "@/lib/lyrics";
import {
  alleluiaParts,
  batchKind,
  chosenOrder,
  coverLines,
  deckSettingsFrom,
  draftName,
  emptyValues,
  fieldElementId,
  fieldOrder,
  framedAlleluia,
  generateInput,
  hasInput,
  isDraft,
  latestFiles,
  moveItem,
  NO_WEEK,
  normalized,
  orderBlocks,
  orderSlideCount,
  orderText,
  roman,
  sameInput,
  snapshotSongs,
  songOrder,
  songSlot,
  valuesFrom,
  WEEKLY_ROWS,
  settingsChanged,
  settingsOf,
  unsavedWork,
  usualFileName,
  warningText,
  weekCode,
  weeklyInput,
  withDeck,
  withType,
  type WeeklyValues,
} from "@/lib/presentations";

/** A song with a chorus and two verses, sung "1, ĐK, 2, ĐK". */
function song(sequence = ["verse_1", "chorus", "verse_2", "chorus"]): LyricsDraft {
  return draftFrom(
    {
      chorus: { id: "chorus", label: "ĐK", slides: ["c1", "c2"] },
      verses: [
        { id: "verse_1", label: "1", slides: ["a1"] },
        { id: "verse_2", label: "2", slides: ["b1"] },
      ],
    },
    sequence,
  );
}

/** What the congregation sees, slide after slide. */
function projected(draft: LyricsDraft) {
  const blocks = new Map(blocksOf(draft).map((block) => [block.id, block]));
  return draft.sequence.flatMap((item) => blocks.get(item.blockId)?.slides.map((slide) => slide.text) ?? []);
}

const ids = (draft: LyricsDraft) => draft.sequence.map((item) => item.blockId);
const verse = (draft: LyricsDraft, id: string) => draft.verses.find((item) => item.id === id)!;

describe("lyrics draft", () => {
  it("round-trips what the server stores", () => {
    const input = draftInput(song());
    expect(input).toEqual({
      lyrics: {
        chorus: { id: "chorus", label: "ĐK", slides: ["c1", "c2"] },
        verses: [
          { id: "verse_1", label: "1", slides: ["a1"] },
          { id: "verse_2", label: "2", slides: ["b1"] },
        ],
      },
      presentationSequence: ["verse_1", "chorus", "verse_2", "chorus"],
    });
    expect(draftInput(draftFrom(input.lyrics, input.presentationSequence))).toEqual(input);
    expect(draftInput(startDraft())).toEqual({
      lyrics: { chorus: null, verses: [{ id: "verse_1", label: "1", slides: [""] }] },
      presentationSequence: ["verse_1"],
    });
  });

  it("shows the order with labels, and every slide of every block it names", () => {
    const draft = song(["chorus", "verse_1", "chorus", "verse_2", "chorus"]);
    expect(sequenceText(draft)).toBe("ĐK, 1, ĐK, 2, ĐK");
    // Repeated choruses are kept, with all their slides.
    expect(projected(draft)).toEqual(["c1", "c2", "a1", "c1", "c2", "b1", "c1", "c2"]);
    const unlabeled = draftFrom({ chorus: null, verses: [{ id: "verse_1", label: "", slides: ["x"] }] }, ["verse_1"]);
    expect(sequenceText(unlabeled)).toBe("#1");
  });

  it("suggests the usual order, starting with the chorus or not", () => {
    expect(suggestedSequence(song(), false)).toEqual(["verse_1", "chorus", "verse_2", "chorus"]);
    expect(suggestedSequence(song(), true)).toEqual(["chorus", "verse_1", "chorus", "verse_2", "chorus"]);
    const chorusOnly = draftFrom({ chorus: { id: "chorus", label: "ĐK", slides: ["c"] }, verses: [] }, []);
    expect(suggestedSequence(chorusOnly, false)).toEqual(["chorus"]);
  });

  it("lists blocks that are never sung", () => {
    expect(notInSequence(song()).map((block) => block.id)).toEqual([]);
    expect(notInSequence(song(["verse_1", "chorus"])).map((block) => block.id)).toEqual(["verse_2"]);
  });
});

describe("lyrics editor changes", () => {
  it("adds a verse, and the chorus after it when the order is the usual one", () => {
    const usual = addVerse(song());
    expect(verse(usual, "verse_3").label).toBe("3");
    expect(ids(usual)).toEqual(["verse_1", "chorus", "verse_2", "chorus", "verse_3", "chorus"]);

    const startsWithChorus = addVerse(song(["chorus", "verse_1", "chorus", "verse_2", "chorus"]));
    expect(ids(startsWithChorus)).toEqual(["chorus", "verse_1", "chorus", "verse_2", "chorus", "verse_3", "chorus"]);

    // An order the admin made by hand only gets the new verse at the end.
    const custom = addVerse(song(["verse_1", "verse_2", "chorus"]));
    expect(ids(custom)).toEqual(["verse_1", "verse_2", "chorus", "verse_3"]);
  });

  it("adds a chorus after each verse when the order lists only the verses", () => {
    const versesOnly = draftFrom(
      {
        chorus: null,
        verses: [
          { id: "verse_1", label: "1", slides: ["a"] },
          { id: "verse_2", label: "2", slides: ["b"] },
        ],
      },
      ["verse_1", "verse_2"],
    );
    const withChorus = addChorus(versesOnly);
    expect(withChorus.chorus?.label).toBe("ĐK");
    expect(ids(withChorus)).toEqual(["verse_1", "chorus", "verse_2", "chorus"]);
    expect(ids(addChorus({ ...versesOnly, sequence: versesOnly.sequence.slice(1) }))).toEqual(["verse_2", "chorus"]);
  });

  it("removes a block from the order without leaving the chorus twice in a row", () => {
    const draft = song();
    expect(ids(removeBlock(draft, verse(draft, "verse_2").key))).toEqual(["verse_1", "chorus"]);
    const chorusFirst = song(["chorus", "verse_1", "chorus", "verse_2", "chorus"]);
    expect(ids(removeBlock(chorusFirst, chorusFirst.chorus!.key))).toEqual(["verse_1", "verse_2"]);
    expect(ids(removeBlock(chorusFirst, verse(chorusFirst, "verse_1").key))).toEqual(["chorus", "verse_2", "chorus"]);
  });

  it("swaps a verse with the chorus without changing what is sung", () => {
    const draft = song();
    const swapped = makeChorus(draft, verse(draft, "verse_1").key);
    expect(swapped.chorus?.slides.map((slide) => slide.text)).toEqual(["a1"]);
    expect(verse(swapped, "verse_1").slides.map((slide) => slide.text)).toEqual(["c1", "c2"]);
    expect(ids(swapped)).toEqual(["chorus", "verse_1", "verse_2", "verse_1"]);
    expect(projected(swapped)).toEqual(projected(draft));
  });

  it("turns a verse into the chorus, and the chorus back into a verse", () => {
    const noChorus = draftFrom(
      {
        chorus: null,
        verses: [
          { id: "verse_1", label: "1", slides: ["a"] },
          { id: "verse_2", label: "ĐK", slides: ["refrain"] },
        ],
      },
      ["verse_1", "verse_2", "verse_1", "verse_2"],
    );
    const chorus = makeChorus(noChorus, verse(noChorus, "verse_2").key);
    expect(chorus.chorus?.slides.map((slide) => slide.text)).toEqual(["refrain"]);
    expect(chorus.verses.map((item) => item.id)).toEqual(["verse_1"]);
    expect(ids(chorus)).toEqual(["verse_1", "chorus", "verse_1", "chorus"]);
    expect(projected(chorus)).toEqual(projected(noChorus));

    const back = makeVerse(chorus);
    expect(back.chorus).toBeNull();
    expect(verse(back, "verse_2").label).toBe("2");
    expect(ids(back)).toEqual(["verse_1", "verse_2", "verse_1", "verse_2"]);
  });

  it("moves slides within a block and across blocks", () => {
    const draft = song();
    const [c1, c2] = draft.chorus!.slides;
    const a1 = verse(draft, "verse_1").slides[0];
    const texts = (value: LyricsDraft) => blocksOf(value).map((block) => block.slides.map((slide) => slide.text));

    expect(texts(moveSlide(draft, c2.key, draft.chorus!.key, c1.key))).toEqual([["c2", "c1"], ["a1"], ["b1"]]);
    expect(texts(shiftSlide(draft, c1.key, 1))).toEqual([["c2", "c1"], ["a1"], ["b1"]]);
    // The last slide of a block goes to the start of the next one, the first to the end of the previous.
    expect(texts(shiftSlide(draft, c2.key, 1))).toEqual([["c1"], ["c2", "a1"], ["b1"]]);
    expect(texts(shiftSlide(draft, a1.key, -1))).toEqual([["c1", "c2", "a1"], [], ["b1"]]);
    expect(shiftKind(draft, c1.key, -1)).toBeNull();
    expect(shiftKind(draft, c1.key, 1)).toBe("within");
    expect(shiftKind(draft, c2.key, 1)).toBe("across");
    expect(shiftKind(draft, verse(draft, "verse_2").slides[0].key, 1)).toBeNull();
  });

  it("adds a slide below another one", () => {
    const draft = song();
    const { draft: next, slideKey } = addSlide(draft, draft.chorus!.key, draft.chorus!.slides[0].key);
    expect(next.chorus!.slides.map((slide) => slide.text)).toEqual(["c1", "", "c2"]);
    expect(next.chorus!.slides[1].key).toBe(slideKey);
  });

  it("reorders the singing order", () => {
    const draft = song();
    const moved = moveInSequence(draft, draft.sequence[1].key, 0);
    expect(ids(moved)).toEqual(["chorus", "verse_1", "verse_2", "chorus"]);
    expect(ids(moveInSequence(draft, draft.sequence[0].key, 99))).toEqual(["chorus", "verse_2", "chorus", "verse_1"]);
  });
});

function generation(overrides: Partial<Generation>): Generation {
  return {
    id: 1,
    presentationId: 7,
    batch: "b1",
    presentationType: "THU_NAM",
    templateVersion: "THU_NAM_v4",
    revision: 1,
    status: "succeeded",
    fileName: "Thứ Năm.pptx",
    sizeBytes: 1000,
    slideCount: 20,
    warnings: [],
    errorMessage: null,
    coverImageId: null,
    createdAt: "2026-12-10T10:00:00Z",
    createdByName: "Admin",
    current: true,
    ...overrides,
  };
}

const ref = (id: number) => ({ id, title: `Bài ${id}`, location: `NL-1.0${id}`, composer: null, hasLyrics: true });

function week(generations: Generation[] = [], overrides: Partial<WeeklyPresentation> = {}): WeeklyPresentation {
  return {
    id: 7,
    revision: 1,
    nhapLe: ref(1),
    dapCaTitle: "TV 144",
    dapCaText: "Lạy Chúa,\nxin chúc tụng Chúa.",
    alleluiaText: "Alleluia, alleluia.",
    dangLe: ref(2),
    hiepLe: [ref(3)],
    ketLe: ref(4),
    sequences: { nhapLe: [null], dangLe: [null], hiepLe: [null], ketLe: [null] },
    createdAt: "2026-12-10T10:00:00Z",
    updatedAt: "2026-12-10T10:00:00Z",
    createdByName: "Admin",
    updatedByName: "Admin",
    // A week saved before drafts: its deck is the one of its last file.
    presentationType: null,
    fileName: null,
    coverImageId: null,
    weekNumber: null,
    liturgicalYear: null,
    season: null,
    generations,
    ...overrides,
  };
}

describe("weekly form", () => {
  it("keeps the order of the Mass", () => {
    expect(WEEKLY_ROWS).toEqual(["nhapLe", "dapCa", "alleluia", "dangLe", "hiepLe", "ketLe"]);
    expect(Object.keys(weeklyInput(emptyValues()))).toEqual([
      "nhapLe",
      "dapCaTitle",
      "dapCaText",
      "alleluiaText",
      "dangLe",
      "hiepLe",
      "ketLe",
      "sequences",
    ]);
    expect(weeklyInput(valuesFrom(week()))).toMatchObject({ nhapLe: 1, dangLe: 2, hiepLe: [3], ketLe: 4, dapCaTitle: "TV 144" });
    expect(weeklyInput(emptyValues())).toMatchObject({ nhapLe: null, hiepLe: [null], ketLe: null });
  });

  it("sends the Hiệp Lễ songs in order, empty places included, and names each place", () => {
    const values = valuesFrom({ ...week(), hiepLe: [ref(3), ref(5)] });
    values.songs.hiepLe.push(songSlot());
    expect(weeklyInput(values).hiepLe).toEqual([3, 5, null]);
    expect(fieldOrder(values)).toEqual([
      "nhapLe",
      "dapCaTitle",
      "dapCaText",
      "alleluiaText",
      "dangLe",
      "hiepLe",
      "hiepLe.1",
      "hiepLe.2",
      "ketLe",
      "presentationType",
      "weekNumber",
      "liturgicalYear",
      "season",
      "fileName",
      "coverImageId",
    ]);
    expect(fieldElementId("hiepLe.2")).toBe("weekly-hiepLe-2");
    expect(fieldElementId("hiepLe")).toBe("weekly-hiepLe");
    // Each place keeps its key (and its search box) when moved.
    const keys = values.songs.hiepLe.map((slot) => slot.key);
    expect(new Set(keys).size).toBe(3);
    expect(moveItem(values.songs.hiepLe, 2, 0).map((slot) => slot.key)).toEqual([keys[2], keys[0], keys[1]]);
    expect(moveItem([1, 2, 3], 0, 1)).toEqual([2, 1, 3]);
    expect(moveItem([1, 2, 3], 2, 3)).toEqual([1, 2, 3]);
  });

  it("sends the order each song is sung in this week, aligned with its places", () => {
    const saved = week([], { hiepLe: [ref(3), ref(5)], sequences: { nhapLe: [null], dangLe: [["verse_1", "chorus"]], hiepLe: [null, ["chorus"]], ketLe: [null] } });
    const values = valuesFrom(saved);
    expect(values.songs.dangLe[0].sequence).toEqual(["verse_1", "chorus"]);
    values.songs.hiepLe.push(songSlot());
    expect(weeklyInput(values).sequences).toEqual({ nhapLe: [null], dangLe: [["verse_1", "chorus"]], hiepLe: [null, ["chorus"], null], ketLe: [null] });
    // A week saved before orders of their own: every song follows its own.
    const old = valuesFrom({ ...week(), sequences: undefined } as unknown as WeeklyPresentation);
    expect(weeklyInput(old).sequences.dangLe).toEqual([null]);

    // Another order is a change of the input; it stays with its song when songs are moved.
    expect(sameInput(values, saved)).toBe(true);
    const changed = { ...values, songs: { ...values.songs, dangLe: [{ ...values.songs.dangLe[0], sequence: null }] } };
    expect(sameInput(changed, saved)).toBe(false);
    const moved = { ...values, songs: { ...values.songs, hiepLe: moveItem(values.songs.hiepLe, 1, 0) } };
    expect(weeklyInput(moved).sequences.hiepLe).toEqual([["chorus"], null, null]);
  });

  it("orders the verses of a song for the week", () => {
    const blocks = orderBlocks({
      chorus: { id: "chorus", label: " ", slides: ["c1", "c2"] },
      verses: [
        { id: "verse_1", label: "1", slides: ["a1"] },
        { id: "verse_2", label: "", slides: ["b1"] },
        { id: "verse_3", label: "3", slides: ["d1"] },
      ],
    });
    // Verses in order, then the chorus; no label: the verse's position, or ĐK.
    expect(blocks.map((block) => [block.id, block.label, block.chorus])).toEqual([
      ["verse_1", "1", false],
      ["verse_2", "#2", false],
      ["verse_3", "3", false],
      ["chorus", "ĐK", true],
    ]);
    expect(orderBlocks(null)).toEqual([]);
    const own = ["verse_1", "chorus", "verse_2", "chorus", "verse_3", "chorus"];
    expect(songOrder(null, blocks, own)).toBe(own);
    // Verses the song no longer has are left out.
    expect(songOrder(["verse_1", "verse_9", "chorus"], blocks, own)).toEqual(["verse_1", "chorus"]);
    expect(songOrder([], blocks, own)).toEqual([]);
    expect(chosenOrder([...own], own)).toBeNull();
    expect(chosenOrder(["verse_1", "verse_2", "chorus"], own)).toEqual(["verse_1", "verse_2", "chorus"]);
    expect(orderText(["verse_1", "verse_2", "chorus", "verse_3", "chorus"], blocks)).toBe("1, #2, ĐK, 3, ĐK");
    expect(orderSlideCount(["verse_1", "chorus", "chorus"], blocks)).toBe(5);
  });

  it("frames the Alleluia verse the way the server does", () => {
    expect(framedAlleluia("Chúa phán: “Nếu ai yêu mến Thầy”.")).toBe("Alleluia! Alleluia! Chúa phán: “Nếu ai yêu mến Thầy”. Alleluia!");
    // Typed with them, as before they were added: not twice.
    expect(framedAlleluia(" Alleluia! Alleluia!  Lời tung hô. Alleluia! ")).toBe("Alleluia! Alleluia! Lời tung hô. Alleluia!");
    expect(framedAlleluia("ALLELUIA, alleluia.\nChúa phán:\n“Nếu ai”.\nAlleluia.")).toBe("Alleluia! Alleluia! Chúa phán:\n“Nếu ai”. Alleluia!");
    expect(framedAlleluia("Allelúia! Câu. ALLELÚIA")).toBe("Alleluia! Alleluia! Câu. Alleluia!");
    expect(framedAlleluia("Hãy hát Alleluia mừng Chúa.")).toBe("Alleluia! Alleluia! Hãy hát Alleluia mừng Chúa. Alleluia!");
    expect(framedAlleluia("Alleluia!")).toBe("Alleluia! Alleluia! Alleluia!");
    expect(alleluiaParts("Alleluia! Alleluia! Chúa phán")).toEqual([
      { text: "Alleluia!", alleluia: true },
      { text: " ", alleluia: false },
      { text: "Alleluia!", alleluia: true },
      { text: " Chúa phán", alleluia: false },
    ]);
    // Not inside another word.
    expect(alleluiaParts("Alleluiaxyz")).toEqual([{ text: "Alleluiaxyz", alleluia: false }]);
  });

  it("cleans text the way the server does", () => {
    expect(normalized("  Lạy   Chúa \r\n\r\n\r\n\r\n xin chúc​ tụng\t ")).toBe("Lạy Chúa\n\nxin chúc tụng");
    expect(normalized("ÐK: Chúa")).toBe("ĐK: Chúa");
    // Decomposed accents (some phones and keyboards) are the same text.
    expect(normalized("Chúa")).toBe("Chúa");
  });

  it("tells whether the form still holds the saved week", () => {
    const saved = week();
    const values = valuesFrom(saved);
    expect(sameInput(values, saved)).toBe(true);
    expect(sameInput({ ...values, dapCaText: "Lạy Chúa,  \r\nxin chúc tụng Chúa.\n" }, saved)).toBe(true);
    expect(sameInput({ ...values, alleluiaText: "Alleluia." }, saved)).toBe(false);
    expect(sameInput({ ...values, songs: { ...values.songs, ketLe: [songSlot()] } }, saved)).toBe(false);
    // Hiệp Lễ: another song, or another order, is a change; an empty place added is not.
    const withSong = (songs: WeeklyValues["songs"]["hiepLe"]): WeeklyValues => ({ ...values, songs: { ...values.songs, hiepLe: songs } });
    expect(sameInput(withSong([...values.songs.hiepLe, songSlot()]), saved)).toBe(true);
    expect(sameInput(withSong([...values.songs.hiepLe, songSlot(ref(5))]), saved)).toBe(false);
    const two = { ...saved, hiepLe: [ref(3), ref(5)] };
    expect(sameInput(withSong([songSlot(ref(5)), songSlot(ref(3))]), two)).toBe(false);
    expect(sameInput(withSong([songSlot(ref(3)), songSlot(ref(5))]), two)).toBe(true);
    expect(hasInput(emptyValues())).toBe(false);
    expect(hasInput({ ...emptyValues(), alleluiaText: "  \n " })).toBe(false);
    expect(hasInput({ ...emptyValues(), dapCaTitle: "TV 22" })).toBe(true);
  });

  it("shows the newest file of each deck, Thursday first", () => {
    const newest = [
      generation({ id: 3, batch: "b2", presentationType: "CN", fileName: "CN.pptx" }),
      generation({ id: 2, batch: "b1", presentationType: "THU_NAM" }),
      generation({ id: 1, batch: "b0", presentationType: "CN", fileName: "CN.pptx", status: "failed" }),
    ];
    expect(latestFiles(week(newest)).map((file) => file.id)).toEqual([2, 3]);
    expect(latestFiles(week([newest[0]])).map((file) => file.id)).toEqual([3]);
  });

  it("names the file after the day and the week until another name is typed", () => {
    const start = deckSettingsFrom(null);
    expect(start).toEqual({ type: "THU_NAM", week: NO_WEEK, fileName: "Thứ Năm", coverImageId: null });
    expect(withType(start, "CN")).toEqual({ type: "CN", week: NO_WEEK, fileName: "CN", coverImageId: null });
    expect(withType({ ...start, fileName: "  " }, "CN").fileName).toBe("CN");
    expect(withType({ ...start, fileName: "Lễ Giáng Sinh" }, "CN").fileName).toBe("Lễ Giáng Sinh");
    // The picture stays when the day changes.
    expect(withType({ ...start, coverImageId: 9 }, "CN").coverImageId).toBe(9);

    // The week, part by part: "Thứ Năm 1B MV".
    const first = withDeck(start, { week: { number: "1" } });
    expect(first.fileName).toBe("Thứ Năm 1");
    const full = withDeck(withDeck(first, { week: { year: "B" } }), { week: { season: "MV" } });
    expect(full).toMatchObject({ week: { number: "1", year: "B", season: "MV" }, fileName: "Thứ Năm 1B MV" });
    expect(withType(full, "CN").fileName).toBe("CN 1B MV");
    expect(withDeck(full, { week: { year: "" } }).fileName).toBe("Thứ Năm 1 MV");
    // A name of its own stays when the week changes.
    expect(withDeck({ ...full, fileName: "Lễ Lá" }, { week: { number: "6" } }).fileName).toBe("Lễ Lá");
    expect(weekCode({ number: "01", year: "", season: "TN" })).toBe("1 TN");
    expect(usualFileName("CN", { number: "", year: "C", season: "" })).toBe("CN C");

    // The server makes the usual name: an empty one is sent, with the week.
    const body = generateInput(emptyValues(), full, null);
    expect(body).toMatchObject({ fileName: "", weekNumber: 1, liturgicalYear: "B", season: "MV", presentationType: "THU_NAM" });
    expect(generateInput(emptyValues(), { ...full, fileName: " Lễ Lá " }, null).fileName).toBe("Lễ Lá");
    expect(generateInput(emptyValues(), start, null)).toMatchObject({ weekNumber: null, liturgicalYear: null, season: null });
  });

  it("fills the Thursday title with the week, in roman numerals", () => {
    expect([1, 4, 9, 14, 19, 28, 34].map(roman)).toEqual(["I", "IV", "IX", "XIV", "XIX", "XXVIII", "XXXIV"]);
    expect(coverLines("THU_NAM", { number: "1", year: "B", season: "MV" })).toEqual(["THỨ NĂM TUẦN I", "MÙA VỌNG", "NĂM B"]);
    expect(coverLines("THU_NAM", NO_WEEK)).toEqual(["THỨ NĂM TUẦN …", "MÙA …", "NĂM …"]);
    expect(coverLines("THU_NAM", { number: "35", year: "", season: "TN" })).toEqual(["THỨ NĂM TUẦN …", "MÙA THƯỜNG NIÊN", "NĂM …"]);
    expect(coverLines("CN", { number: "1", year: "B", season: "MV" })).toEqual([]);
  });

  it("starts like the week's last file and makes a failed file again with its own settings", () => {
    const last = generation({ id: 3, presentationType: "CN", fileName: "CN Giáng Sinh.pptx", coverImageId: 9 });
    const saved = week([last, generation({ id: 2 })]);
    expect(deckSettingsFrom(saved)).toEqual({ type: "CN", week: NO_WEEK, fileName: "CN Giáng Sinh", coverImageId: 9 });
    expect(settingsOf(generation({ fileName: "Thứ Năm 2A TN.PPTX" })).fileName).toBe("Thứ Năm 2A TN");
    // Made again with the week of the form: its usual name follows it.
    const again = settingsOf(generation({ fileName: "Thứ Năm 2A TN.pptx" }), { number: "2", year: "A", season: "TN" });
    expect(generateInput(emptyValues(), again, 7)).toMatchObject({ fileName: "", weekNumber: 2 });

    const settings = deckSettingsFrom(saved);
    expect(settingsChanged(settings, settings)).toBe(false);
    expect(settingsChanged(withType(deckSettingsFrom(null), "CN"), deckSettingsFrom(null))).toBe(false);
    expect(settingsChanged({ ...settings, coverImageId: 10 }, settings)).toBe(true);
    expect(settingsChanged({ ...settings, fileName: "CN Giáng Sinh  " }, settings)).toBe(false);
    expect(settingsChanged({ ...deckSettingsFrom(null), fileName: "Tuần 3" }, deckSettingsFrom(null))).toBe(true);
    expect(settingsChanged(withDeck(settings, { week: { season: "GS" } }), settings)).toBe(true);

    const body = generateInput(valuesFrom(saved), { ...settings, fileName: "  CN 21-12 " }, saved.id);
    expect(body).toMatchObject({ presentationId: 7, presentationType: "CN", fileName: "CN 21-12", coverImageId: 9, nhapLe: 1 });
    expect(body).not.toHaveProperty("types");
  });

  it("opens a draft with the deck and the week it was saved with", () => {
    const old = generation({ id: 3, presentationType: "THU_NAM", coverImageId: 2 });
    const draft = week([old], { presentationType: "CN", fileName: "CN Lễ Lá", coverImageId: 4 });
    expect(deckSettingsFrom(draft)).toEqual({ type: "CN", week: NO_WEEK, fileName: "CN Lễ Lá", coverImageId: 4 });
    // No name of its own: the usual one of its day and week.
    expect(deckSettingsFrom(week([], { presentationType: "CN" })).fileName).toBe("CN");
    const dated = week([], { presentationType: "THU_NAM", weekNumber: 3, liturgicalYear: "A", season: "MV" });
    expect(deckSettingsFrom(dated)).toMatchObject({ week: { number: "3", year: "A", season: "MV" }, fileName: "Thứ Năm 3A MV" });
    // Saved before the week was part of the name.
    expect(deckSettingsFrom(week([], { presentationType: "THU_NAM", fileName: "THỨ 5", weekNumber: 3 })).fileName).toBe("Thứ Năm 3");
  });

  it("tells when there is work to save as a draft", () => {
    const start = deckSettingsFrom(null);
    expect(unsavedWork(emptyValues(), start, null)).toBe(false);
    // Only the other day chosen for a new week: nothing worth a draft yet.
    expect(unsavedWork(emptyValues(), withType(start, "CN"), null)).toBe(false);
    expect(unsavedWork({ ...emptyValues(), dapCaTitle: "TV 22" }, start, null)).toBe(true);
    expect(unsavedWork(emptyValues(), { ...start, coverImageId: 3 }, null)).toBe(true);
    expect(unsavedWork(emptyValues(), withDeck(start, { week: { number: "2" } }), null)).toBe(true);

    const saved = week([], { presentationType: "THU_NAM", weekNumber: 2 });
    const values = valuesFrom(saved);
    const settings = deckSettingsFrom(saved);
    expect(unsavedWork(values, settings, saved)).toBe(false);
    expect(unsavedWork({ ...values, songs: { ...values.songs, hiepLe: [...values.songs.hiepLe, songSlot()] } }, settings, saved)).toBe(false);
    expect(unsavedWork(values, withType(settings, "CN"), saved)).toBe(true);
    expect(unsavedWork(values, { ...settings, fileName: "Tuần 3" }, saved)).toBe(true);
    expect(unsavedWork(values, withDeck(settings, { week: { number: "3" } }), saved)).toBe(true);
    expect(unsavedWork({ ...values, alleluiaText: "Alleluia." }, settings, saved)).toBe(true);
  });

  it("calls a week a draft until a file is made from its input as it is", () => {
    expect(isDraft(week())).toBe(true);
    expect(isDraft(week([generation({})]))).toBe(false);
    expect(isDraft(week([generation({ current: false })]))).toBe(true);
    expect(isDraft(week([generation({ status: "failed" })]))).toBe(true);
    const listed = { presentationType: "THU_NAM" as const, fileName: null, weekNumber: null, liturgicalYear: null, season: null };
    expect(draftName(listed)).toBeNull();
    expect(draftName({ ...listed, fileName: "THỨ 5" })).toBeNull();
    expect(draftName({ ...listed, fileName: "Thứ Năm" })).toBeNull();
    expect(draftName({ ...listed, presentationType: "CN", fileName: "CN Lễ Lá" })).toBe("CN Lễ Lá");
    expect(draftName({ ...listed, weekNumber: 1, liturgicalYear: "B", season: "MV" })).toBe("Thứ Năm 1B MV");
  });

  it("reads the songs of a batch, also from files made before several Hiệp Lễ songs", () => {
    const song = (id: number) => ({ id, title: `Bài ${id}`, location: "HL-1.01" });
    expect(snapshotSongs({ songs: { hiepLe: [song(3), song(5)] } }, "hiepLe").map((item) => item.id)).toEqual([3, 5]);
    expect(snapshotSongs({ songs: { hiepLe: song(3) } }, "hiepLe").map((item) => item.id)).toEqual([3]);
    expect(snapshotSongs({ songs: {} }, "ketLe")).toEqual([]);
    expect(snapshotSongs({}, "ketLe")).toEqual([]);
  });

  it("names what a click made", () => {
    expect(batchKind({ generations: [generation({}), generation({ presentationType: "CN" })] })).toBe("both");
    expect(batchKind({ generations: [generation({ presentationType: "CN" })] })).toBe("CN");
  });

  it("translates warnings from the server", () => {
    const t = createTranslator("vi");
    expect(warningText(t, { key: "warnings.hiddenSlidesSkipped", params: { count: 1 } })).toBe("Đã bỏ qua 1 slide ẩn.");
    const params = { section: "NHẬP LỄ", title: "Trời Cao", block: "ĐK", slide: 2, count: 2 };
    expect(warningText(t, { key: "warnings.slideSplit", params })).toBe(
      "NHẬP LỄ – Trời Cao: slide 2 của ĐK quá dài nên được chia thành 2 slide.",
    );
  });
});
