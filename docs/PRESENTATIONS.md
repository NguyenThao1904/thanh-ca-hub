# Weekly PowerPoint decks: analysis and design

The choir projects two decks every week: **Thứ Năm 1B MV.pptx** (Thursday Mass) and
**CN 1B MV.pptx** (Sunday Mass), named after the week of the liturgical year. Until now they were assembled by hand by copying slides out of one old PowerPoint
file per song. This feature moves the lyrics into the database once, and then builds either deck
from a short weekly form. The two decks are the same except their first slide and a separator
before Alleluia on Sunday.

```
Old one-song .pptx ──(once per song: import, review, confirm)──► lyrics in the database
                                                                       │
Weekly form (4 songs + Đáp ca + Alleluia) ──────────────────────────────┤
                                                                       ▼
        + Thứ Năm or Chúa Nhật, week (Tuần, Năm, Mùa), file name, optional first-slide picture
                                                                       ▼
                                             one shared rendering engine
                                               ├─ template "Thứ Năm" ──► Thứ Năm 1B MV.pptx (or the name typed)
                                               └─ template "CN"      ──► CN 1B MV.pptx
```

The old files are read **once**, at import time. The weekly generator never opens them: the
database is the only source of the lyrics.

Contents: 1. Architecture · 2. Database changes · 3. Song lyric data model · 4. Legacy import
strategy · 5. Import-review UX · 6. Weekly form UX · 7. Generation architecture · 8. The THỨ 5
reference · 9. The CN reference · 10. PowerPoint library · 11. Template configuration ·
12. Validation rules · 13. Security · 14. Implementation phases.

---

## 1. Recommended system architecture

Three layers that do not know about each other's internals:

| Layer | What it holds | Where |
|---|---|---|
| **Song library** | Songs, with optional *presentation lyrics*: verses and chorus as slides, and the order to sing them | `songs.lyrics`, `songs.presentation_sequence` |
| **Weekly input** | Which song is sung at Nhập lễ, Dâng lễ, Hiệp lễ (one or several), Kết lễ (by id, never a copy of the lyrics), the order of a song's verses when that week sings it differently, plus the Đáp ca and Alleluia text typed for that week | `weekly_presentations`, `weekly_presentation_songs` |
| **Rendering** | Templates (configuration) and one engine that turns *content* into an editable .pptx | `thanhca/presentation/` |

Backend modules (Python, like the rest of the server):

```
thanhca/presentation/
  content.py      WeeklyContent: the week's songs (already resolved to slides), Đáp ca, Alleluia
  templates/      base.py (what a template is), thu_nam.py, cn.py (the two templates' values)
  fit.py          font size choice (80→78→76→74→72 pt) and slide splitting
  render.py       the engine: WeeklyContent + template → .pptx bytes (python-pptx)
  measure.py      the editor's hints: how each slide will fit, measured with render.py's layout
  legacy.py       reads lyrics out of an old .pptx (import only)
  assets/         separator.png (the parish logo slide shown between sections)
thanhca/services/lyrics.py         validation and saving of a song's presentation lyrics; fit hints
thanhca/services/presentations.py  weekly input, generation, history, downloads
thanhca/routers/presentations.py   HTTP endpoints (admin only)
```

Generation is synchronous: a deck of ~40 slides is built in well under a second, so a request
returns the finished file. Each click on **Tạo PowerPoint** builds one deck: the day chosen in the
form (Thứ Năm or Chúa Nhật), under the file name shown there, with the first-slide picture if one
was uploaded. Making the other day's deck for the same week is a second click; the input is not
saved again when it has not changed.

No AI is used anywhere in weekly generation; legacy import uses deterministic rules only.

## 2. Database changes

One migration (`0002_presentations`), no change to existing data:

**`songs`** gets two nullable JSON columns (JSONB on PostgreSQL):

| Column | Meaning |
|---|---|
| `lyrics` | `{"verses": [...], "chorus": {...} \| null}` (section 3). `NULL` = no presentation data yet |
| `presentation_sequence` | `["chorus", "verse_1", "chorus", ...]`; set exactly when `lyrics` is set |

The song list only needs to know *whether* lyrics exist ("✓ Có dữ liệu trình chiếu"), which is
`lyrics IS NOT NULL`. The text is not added to the search index (search stays as it is).

**`weekly_presentations`**: one row per weekly input. A draft ("Lưu nháp") is a row whose input
may be incomplete (any song slot or text empty); it is checked when a deck is made from it.

| Column | Type | Notes |
|---|---|---|
| `id` | bigint PK | |
| `nhap_le_song_id`, `dang_le_song_id`, `hiep_le_song_id`, `ket_le_song_id` | FK → songs, `ON DELETE SET NULL` | a deleted song leaves an empty slot, never a broken row |
| `dap_ca_title` | varchar(200) | e.g. `Tv 144` (optional) |
| `dap_ca_text` | text | the response, as typed |
| `alleluia_text` | text | as typed |
| `revision` | int | +1 on every change; tells which generated files match the current input |
| `presentation_type` | `THU_NAM` \| `CN`, nullable | the deck last made or saved with the draft (check constraint); null for weeks saved before drafts |
| `file_name` | varchar(100), nullable | its file name without `.pptx`; null for the usual name (the day and the week: `Thứ Năm 1B MV`) |
| `week_number`, `liturgical_year`, `season` | int (1–34), varchar(1) (`A`/`B`/`C`), varchar(10) (`MV`, `GS`, `MC`, `PS`, `TN`), all nullable | the week of the liturgical year the deck is for: the usual file name and the Thursday title. Kept with the deck (a change is not a new revision). Added by migration `0008_liturgical_week` |
| `song_sequences` | JSON, nullable | songs sung in an order of their own this week ("Thứ tự hát"): `{"dang_le": {"31": ["verse_1", "verse_2", "chorus", "verse_3", "chorus"]}}`, by section and song id, so an order follows its song when songs are moved. A song not listed follows its own `presentation_sequence`; null when none has an order of its own. Added by migration `0007_song_sequences` |
| `cover_image_id` | int, nullable, indexed | its first-slide picture. No foreign key: SQLite cannot add one to an existing table without rebuilding it, which would delete the rows referring to the week (migration `0005_presentation_drafts`); pictures are only deleted when no week and no file uses them |
| `created_at/by`, `updated_at/by` | | like songs |

**`weekly_presentation_songs`**: the songs sung after the first one of a section (Hiệp lễ can have
up to 5 songs; the first stays in `hiep_le_song_id`). Added by migration 0003, which only creates
this table.

| Column | Type | Notes |
|---|---|---|
| `id` | bigint PK | |
| `presentation_id` | FK → weekly_presentations, `ON DELETE CASCADE` | |
| `section` | varchar(10) | `hiep_le` (check constraint allows any song section, so another section can get the option without a database change) |
| `position` | int ≥ 1 | 1 for the second song, 2 for the third…; unique with `presentation_id`, `section` |
| `song_id` | FK → songs, `ON DELETE CASCADE` | a deleted song leaves the list |

**`presentation_generations`**: the generation history, one row per file attempt.

| Column | Type | Notes |
|---|---|---|
| `id` | bigint PK | |
| `presentation_id` | FK → weekly_presentations, `ON DELETE CASCADE` | |
| `batch` | char(32) | one per click (files made before one deck per click may share one: "Tạo cả 2") |
| `presentation_type` | `THU_NAM` \| `CN` | check constraint |
| `template_version` | varchar(40) | `THU_NAM_v4`, `CN_v4` (v3: before the week filled the Thursday title and the Sunday separator before Alleluia; v2: before the Alleluias were added around the verse; v1: before the shared template) |
| `revision` | int | the input revision it was built from |
| `status` | `succeeded` \| `failed` | check constraint |
| `file_name` | varchar(255) | `Thứ Năm 1B MV.pptx`, `CN 1B MV.pptx` (`Thứ Năm.pptx`, `CN.pptx` without a week), or the name typed in the form |
| `cover_image_id` | FK → presentation_images, `ON DELETE SET NULL`, nullable | the first slide's background picture |
| `storage_key` | varchar(100), unique, nullable | `presentations/<random>.pptx`; null when failed |
| `size_bytes`, `slide_count` | int, nullable | |
| `warnings` | JSON list | e.g. a slide that had to be split |
| `error_message` | varchar(200), nullable | translation key of the failure |
| `inputs` | JSON | snapshot of the input used (song ids, titles, locations, texts), so history stays readable after edits; each section's songs are a list in the order sung (files made before several Hiệp lễ songs have one object per section) |
| `created_at`, `created_by` | | |

**`presentation_images`** (migration `0004_cover_images`): pictures uploaded for the first slide.

| Column | Type | Notes |
|---|---|---|
| `id` | int PK | |
| `storage_key` | varchar(100), unique | `presentation-images/<32 hex>.jpg` in the file storage |
| `file_name` | varchar(255) | the name of the file uploaded (shown only to admins) |
| `width`, `height`, `size_bytes` | | of the stored picture |
| `created_at`, `created_by` | FK → users, `ON DELETE SET NULL` | |

A picture is stored as soon as it is chosen (so the form can show it), and kept once a deck or a
draft uses it. Pictures no file and no week refers to are removed after a day by `thanhca cleanup`
(the form was left), and with the week when it is deleted, unless another week or file uses them.

## 3. Song lyric data model

Stored on the song, exactly in the shape of the specification (the API uses the same names):

```json
{
  "lyrics": {
    "verses": [
      {"id": "verse_1", "label": "1", "slides": ["Slide 1 text", "Slide 2 text"]},
      {"id": "verse_2", "label": "2", "slides": ["…"]}
    ],
    "chorus": {"id": "chorus", "label": "ĐK", "slides": ["Chorus slide 1", "Chorus slide 2"]}
  },
  "presentationSequence": ["verse_1", "chorus", "verse_2", "chorus"]
}
```

- A **slide** is the text of one projected slide, with its line breaks. Slide boundaries come from
  the old decks and are kept; nothing is merged automatically.
- **Verse ids** are opaque (`verse_1`, `verse_2`, … in order of creation) and never change when a
  verse is renamed or reordered. The **label** is what is shown: `1`, `2`, `3`, or anything short
  (`Kết`). The chorus id is always `chorus`; its label defaults to `ĐK`.
- **`presentationSequence`** lists block ids in singing order. Repeats are explicit (the chorus
  after every verse appears every time). The generator follows it exactly and shows every slide of
  each referenced block. A song may start with the chorus. Blocks may exist without being in the
  sequence (the editor warns about them). It is the song's own order: a week can sing the song in
  another order without changing the song (section 6, **Thứ tự hát**).
- On a slide the label is written as in the choir's decks: `1. ` for numbers, `ĐK: ` otherwise,
  repeated on every slide of the block (template option). Choruses are italic (template option).

## 4. Legacy PowerPoint import strategy

`thanhca/presentation/legacy.py`, deterministic, run when an admin uploads an old file. Nothing
is saved by the import itself.

1. **Open safely**: must be a ZIP with `ppt/presentation.xml`; at most 40 MB; limits on the number
   of entries and on the unpacked size of each XML part (zip-bomb protection); XML parsed without
   DTDs, entities or network access. Pictures and media are never decoded.
2. **Slides in presentation order** (from `presentation.xml`), hidden slides skipped (reported).
3. **Text per slide**: every text shape, groups included, sorted top-to-bottom then
   left-to-right. Paragraphs and soft line breaks become line breaks. Text is cleaned with
   `clean_lyrics` (Unicode NFC, `Ð` (U+00D0, seen in the CN deck as "ÐK") → `Đ`, non-breaking
   spaces → spaces, repeated spaces collapsed, at most one empty line).
4. **Headings are separated from lyrics**: a shape or first paragraph that starts with a section
   name (`NHẬP LỄ:`, `Đáp ca:`, `DÂNG LỄ`, `HIỆP LỄ`, `KẾT LỄ`), or whose text is much smaller than
   the slide's lyrics and sits above them, is a heading. `HIỆP LỄ: ĐỂ CHÚA ĐẾN` gives the section and
   the title `ĐỂ CHÚA ĐẾN`.
5. **Title slide**: a first slide without a label that shows the song's title is not lyrics. One
   line counts as the title when it matches the title of the song being imported or the file name
   (`De-Chua-Den.pptx`, accents and punctuation aside), or when it is in capitals right before the
   first labelled slide. The title with one or two short credit lines under it
   (`ĐỂ CHÚA ĐẾN / Lm. Thành Tâm`) counts only when it matches the song's title or the file name,
   since two lines could as well be lyrics. The slide is marked in the review and reported.
6. **Labels** at the start of the lyric text: `ĐK` / `ÐK` / `DK` / `Điệp khúc` → chorus; `1.`,
   `2:`, `3)` and `PK1`, `PK 2:`, `Phiên khúc 3` → verse 1, 2, 3. The label is removed from the
   text and kept as structure.
7. **Grouping**: consecutive slides of the same block become its slides. A slide without a label
   continues the current block (the choir often drops the label on the second slide). A slide with
   the same label continues the block too, unless its text equals the block's first slide, which
   means the block is sung again.
8. **Blocks and sequence**: each verse number becomes one verse, all chorus occurrences become the
   one chorus, and the order of occurrences becomes `presentationSequence`
   (ĐK, 1, ĐK, 2, ĐK → `chorus, verse_1, chorus, verse_2, chorus`). If repeated occurrences differ,
   the first is kept and a warning shows both. A chorus written only once in the file stays once
   in the order: nothing is guessed, and the editor offers the usual order (`1, ĐK, 2, ĐK`) as a
   one-click suggestion.
9. **Whole weekly decks**: slides without text (the logo separator, picture covers) and section
   headings split a deck into *segments*. Each segment is one song candidate; Đáp ca and Alleluia
   segments are recognised and not offered as songs. The admin picks the segment; the one whose
   title matches the song is preselected. A single-song file is simply one segment.
10. **Warnings** (shown in the review): no lyrics found, first slides without a label, title slide
    skipped, repeated chorus/verse differs, slides without text skipped, hidden slides skipped,
    several songs in the file.

AI-assisted extraction is not used. If it were ever added, it would only propose a structure in
the same review screen; weekly generation would still never use it.

## 5. Import-review UX

The lyrics are edited in the section **Lời trình chiếu** of the song's edit page
(`/songs/:id/edit#lyrics`, admins only). The song page links there: **[ Nhập dữ liệu PowerPoint ]**
(`?import=1` puts the focus on the import button) and **[ Chỉnh sửa lời trình chiếu ]**.

1. **[ Nhập dữ liệu PowerPoint ]** → choose a `.pptx` → `POST /api/presentation-import` (the file
   and the song's title as typed in the form) returns the proposed structure. The file is read in
   memory and discarded.
2. The editor is filled with the proposal (not saved), with a notice: "Đây là bản nhập thử từ
   “De-Chua-Den.pptx”. Kiểm tra rồi bấm Lưu." Warnings are listed under it. For decks with several
   songs, a selector shows each segment (`HIỆP LỄ: ĐỂ CHÚA ĐẾN · slides 17–25`).
3. Every slide of the original file is shown in a collapsible panel (number, text, the block it
   went into, or "title slide"), so the admin can compare.
4. The admin corrects anything with the normal editor: edit text, change labels, mark a block as
   the chorus, reorder slides, move a slide to the next or previous block, add/remove slides and
   verses, reorder the sequence.
5. **[ Lưu bài hát ]** saves the song with its lyrics (`PUT /api/songs/{id}/lyrics`, or `DELETE`
   when the section was emptied); **[ Bỏ bản nhập ]** puts back what was there before the import.
   Leaving the page with unsaved changes asks first.

The **editor** itself (also used without any import):

- Blocks as cards: chorus card, verse cards (label field, slides as text areas with a live
  "fits at 80 pt / smaller / will be split" hint). The hint comes from the server
  (`POST /api/presentation-fit`, half a second after typing stops, nothing saved), measured with
  the generator's own layout: the worst case of the two templates, the first slide under its
  heading.
- Add/delete/reorder slides and verses with buttons and drag and drop; "Đổi thành ĐK" / "Đổi
  thành lời" swaps a verse and the chorus.
- **Thứ tự trình chiếu**: the sequence as chips that can be dragged, removed or added
  ("+ ĐK", "+ 1", …), and a one-click "1, ĐK, 2, ĐK, …" suggestion.
- Members see the lyrics read-only on the song page; no raw JSON anywhere.

## 6. Weekly form UX

Page **Tạo PowerPoint** (`/presentations`, admins only; menu item under Admin):

```
BẢN NHÁP (only when there are drafts other than the week open)
  Thứ Năm  CN Lễ Lá.pptx  [Đã sửa sau khi tạo tệp]      [ Tiếp tục soạn ] [🗑]
  Chúa Là Mục Tử · …   Lưu 13:38 16 thg 12, 2026 · Admin
─────────────────────────────────────────────────────────────
Nhập Lễ    [ search song… ]  → TRỜI CAO · NL-1.03 · Lm. … · ✓ Có dữ liệu trình chiếu
Đáp Ca     Tham chiếu [ Tv 144 ]   Lời đáp [ multi-line ]
Alleluia   [ multi-line: only the verse ]   Trên slide: Alleluia! Alleluia! … Alleluia!
Dâng Lễ    [ search song… ]
Hiệp Lễ    1. [ search song… ]  [↑] [↓] [🗑]
           2. [ search song… ]  [↑] [↓] [🗑]
           [ + Thêm bài hát ]
Kết Lễ     [ search song… ]
─────────────────────────────────────────────────────────────
TỆP SẼ TẠO
Tạo cho        (•) Thứ Năm  · slide đầu có tiêu đề tuần    ( ) Chúa Nhật · slide đầu để trống,
                                                               slide ngăn cách trước Alleluia
Tuần lễ        Tuần [ 1 ]   Năm [ B ▾ ]   Mùa [ MV – Mùa Vọng ▾ ]
Tên tệp        [ Thứ Năm 1B MV   ].pptx
Hình slide đầu ┌────────16:9 preview────────┐  [ Chọn hình ] / [ Đổi hình ] [ Bỏ hình ]
               └────────────────────────────┘

[ Tạo PowerPoint ]  [ Lưu nháp ]
Đã tự động lưu nháp lúc 13:38.
```

- **Alleluia**: only the verse is typed (`Chúa phán: “Nếu ai yêu mến Thầy…”.`). The deck adds
  "Alleluia! Alleluia!" before it and "Alleluia!" after it, on its first and last line; Alleluias
  typed at either end (weeks saved before) are not repeated. **Trên slide** under the field shows
  the slide's text as it will be projected, the word Alleluia in yellow.
- Fields are always in liturgical order.
- **Tạo cho** chooses the deck. **Tuần lễ** (optional, each part on its own): the week number
  (1–34, else `errors.weekNumber`), the year (A, B, C) and the season (MV Mùa Vọng, GS Mùa Giáng
  Sinh, MC Mùa Chay, PS Mùa Phục Sinh, TN Mùa Thường Niên). They fill the Thursday title
  (`THỨ NĂM TUẦN I / MÙA VỌNG / NĂM B`, the week in roman numerals); a part not given is `…` on
  the slide, and the speaker note asks to type it in PowerPoint (no note once all are given).
- **Tên tệp** is made from the day and the week, the parts given only: `Thứ Năm 1B MV`,
  `CN 1B MV`, `Thứ Năm 28 TN`, `Thứ Năm` without a week. It follows the day and the week until
  the admin types another name (**Dùng tên tự động** goes back to it). The form sends an empty name
  for the usual one and the server makes it; a name typed is cleaned (characters Windows refuses
  become `-`, `.pptx` is added, 100 characters at most).
- **Hình slide đầu** (optional): JPG, PNG or WEBP up to 20 MB, uploaded at once. The server turns
  it upright, crops its middle to 16:9, scales it to 2560 px wide at most and keeps it as JPEG;
  the preview shows the first slide as it will look (the Thursday title over the picture, or the
  picture alone for Sunday). The picture stays when the day is changed.
- A saved week opens with the deck it was last made or saved with (day, week, name, picture; for
  a week saved before drafts, those of its last file). Names saved before the week was part of
  them (`THỨ 5`) count as the usual name.
- **Lưu nháp** saves the week as it is, complete or not, with the deck set up, and builds nothing
  (empty places are not kept). A new week gets its address (`/presentations/:id`) and the form
  goes on as it was. The form also saves the draft **on its own**: when the admin goes to another
  page (the page changes once it is saved; if saving fails, the admin chooses to stay or leave),
  and after **3 minutes** without anything typed, clicked or scrolled (once per pause). Saving
  never disables the fields. A new week needs something chosen or typed, a picture or a name of
  its own before it is worth a draft; closing or reloading the tab still gets the browser's
  warning.
- **Bản nháp** above the form: the weeks whose input, as saved, has no file made from it (new
  weeks, and weeks changed since their files, marked "Đã sửa sau khi tạo tệp"), most recently
  saved first, 20 at most: their day, typed file name, songs, when and by whom. **[ Tiếp tục soạn ]**
  opens one; **[🗑]** deletes it (and its files, for a week that has some), after asking.
- **Song picker**: type a title, location code (`NL-1.03`), composer or first sentence; results
  show title, location, composer and the presentation-data badge. Search uses the existing song
  search, so accents are optional.
- **Several Hiệp lễ songs**: **[ Thêm bài hát ]** adds a place (5 at most). With more than one,
  each place is numbered and can be moved up or down or removed; the decks show them in that
  order, each with its own `HIỆP LỄ: …` heading and the logo slide between them. An empty place
  that was added is reported on its own when generating ("Chọn một bài hát.").
- **Thứ tự hát** (order sung): under each chosen song with lyrics, its verses and choruses as
  chips in the order they will be projected, starting from the song's own order ("Theo bài hát").
  Chips can be dragged, moved with ← →, or removed (×); **+ 1**, **+ 2**, **+ ĐK**… add a verse
  or the chorus at the end, so a song of 4 verses can be sung `1, 2, ĐK, 3, ĐK`. The order is then
  marked "Riêng tuần này" and **[ Về thứ tự của bài: … ]** goes back to the song's own. It belongs
  to the week only (both decks made from it); the song is not changed. **Xem lời từng đoạn** shows
  the text of each verse to choose from. An order equal to the song's own is not kept, so later
  changes to the song apply; choosing another song in a place starts from that song's order.
- **A song without data** can be selected (no crash). It shows "Bài hát này chưa có dữ liệu trình
  chiếu." and, for admins, **[ Nhập dữ liệu PowerPoint ]** and **[ Chỉnh sửa lời trình chiếu ]**
  (open the song's editor in a new tab; coming back refreshes the badge). Generation is blocked
  with a clear field error until it has data.
- **One action, Tạo PowerPoint.** It checks that the input is complete, saves it (creating the
  weekly record the first time, at `/presentations/:id`), then generates the chosen deck. Results
  appear under the form, the newest file of each day: slide count, size, warnings,
  **[ Tải xuống ]**, or the error with **[ Thử lại ]** (makes that file again with its own day,
  name and picture).
- Changing the input after generating (in the form, or saved in a draft) shows a notice, and a file
  made before the change is marked "Tạo từ dữ liệu cũ".
- **Lịch sử** below the form: every click (date, who, which deck, the songs, the file to
  download, failed ones marked), 20 per page. **[ Mở ]** loads that week into the form
  (`/presentations/:id`) to regenerate or change it; **[ Tuần mới ]** starts an empty form;
  **[ Xóa ]** deletes a week and its files.

## 7. PowerPoint generation architecture

```
POST /api/presentations/generate
{"presentationId": null, "nhapLe": 12, "dapCaTitle": "Tv 144", "dapCaText": "…",
 "alleluiaText": "…", "dangLe": 31, "hiepLe": [40, 52], "ketLe": 7,
 "sequences": {"dangLe": [["verse_1", "verse_2", "chorus", "verse_3", "chorus"]], "hiepLe": [null, null]},
 "presentationType": "CN", "weekNumber": 1, "liturgicalYear": "B", "season": "MV",
 "fileName": "", "coverImageId": 5}
  1. load the songs once; check the input is complete (a song with lyrics in every section and in
     every Hiệp lễ place, Đáp ca text, Alleluia text) and that the picture still exists → 422 with
     field errors, nothing saved. Hiệp lễ is a list in the order sung (a single id is still
     accepted); a problem with its second song is reported on "hiepLe.1", the third on "hiepLe.2"
     `sequences` gives each section's songs, in the same places, the order sung this week (null or
     missing: the song's own); verses the song no longer has are left out, and an order left
     empty is a field error (errors.sequenceEmpty)
  2. WeeklyContent: slides resolved from each song's order this week, or its own sequence
  3. save the input: a new week when presentationId is null, otherwise revision + 1 if it changed
  4. file name: the one typed, or the day and the week (`CN 1B MV.pptx`)
     render(content with the week, template, cover_image=picture, title=file name) → bytes, slide count, warnings
     store as presentations/<random>.pptx
     record a generation row (succeeded, or failed with the error, ready for Thử lại)
  5. commit; return the week with all its files, newest first
```

| Endpoint (all admin only) | What it does |
|---|---|
| `POST /api/presentations/generate` | the above |
| `POST /api/presentations/draft` | the same body, saved as it is ("Lưu nháp"): only the picture must still exist (422 `errors.coverImageGone`), unknown songs and empty places are left out, a change of the input is a new revision, nothing is built; returns the week |
| `GET /api/presentations/drafts` | `{items, total}`: weeks without a succeeded file of their current revision, most recently saved first (20 at most) |
| `GET /api/presentations/history?page=` | every click, newest first, 20 per page |
| `GET /api/presentations/{id}` | a week's input and files |
| `DELETE /api/presentations/{id}` | a week and its stored files |
| `GET /api/presentations/{id}/files/{fileId}` | one generated deck |
| `POST /api/presentation-images` | multipart `file` → the picture prepared and stored for the first slide (201) |
| `GET /api/presentation-images/{id}` | that picture (the form's preview) |
| `PUT` / `DELETE /api/songs/{id}/lyrics` | save / remove a song's presentation lyrics |
| `POST /api/presentation-import` | multipart: `file`, optional `title` or `songId` → the import proposal |
| `POST /api/presentation-fit` | lyrics (and the song's title) → font size and splitting of each slide |

The engine (`render.py`), shared by both templates:

- Starts from python-pptx's blank deck, set to 16:9 widescreen (13.333 × 7.5 in); the master gets
  the dark blue background and light text colours, so slides added later by hand in PowerPoint
  look right; only the Blank layout is kept. Document properties are reset (no personal data).
- Walks the template's **structure** (`cover, nhap_le, separator, dap_ca, alleluia, …`) and
  creates slides for each item.
- **Cover**: the template's lines (none for CN) with the week filled in (`{week}` in roman
  numerals, `{season}`, `{year}`; `…` for a part not given), at the largest size from 80 pt down
  to 60 pt where each stays on one line, and the speaker note while a part is missing (none for
  CN). A picture chosen
  in the form becomes the slide's own background (PowerPoint's Format Background → Picture fill,
  stretched; it is already 16:9), so the text stays editable on top and the picture can be changed
  in PowerPoint like any background.
- **Song sections**: the first slide carries the heading `NHẬP LỄ: TRỜI CAO` (yellow, bold, 40 pt,
  shrinking to 28 pt only if needed to stay on one line); every saved slide becomes one slide.
  Several Hiệp lễ songs follow each other, each with its own heading, with the separator picture
  between them (`separator_between_songs` in the template; `False` puts them back to back).
- **Đáp ca**: heading `ĐÁP CA: TV 144`, then the response. **Alleluia**: the verse typed between
  the template's `alleluia_opening` ("Alleluia! Alleluia!") and `alleluia_closing` ("Alleluia!")
  (`content.framed_alleluia`; Alleluias typed at either end are dropped first), every word
  "Alleluia" highlighted in yellow as in the reference.
- **Fitting** (`fit.py`): each text is tried at 80, 78, 76, 74, 72 pt; the largest size at which
  it fits is used. Text that does not fit at 72 pt is split over more slides, at the best place
  (line break, then end of sentence, then comma, then a space); never shrunk further. Song slides
  keep their saved boundaries; a split only happens when one saved slide is too long, and is
  reported as a warning naming the song and slide.
- The measurements use the real Arial Bold / Bold Italic advance widths (all Vietnamese letters,
  `arial_metrics.json`) and PowerPoint's line height (1.2 × size). Checked against PowerPoint's
  own layout of the choir's reference slides: identical line breaks for every bold Arial text box.
- Every text is a real text box: one paragraph per line, Arial for Latin and complex scripts,
  language `vi-VN`, explicit size/colour/bold/italic/spacing, no autofit. Nothing is an image
  except the separator logo.

## 8. Analysis of the THỨ 5 reference ("THỨ 5 2B MV.pptx")

Read programmatically (XML of every slide, master and theme) and rendered through PowerPoint.

- **Format**: 16:9, 13.333 × 7.5 in. One master, background solid **#002060** (the blue hex the
  specification left open), text colour map swapped so default text is white. All slides use the
  Blank layout; all text uses explicit **Arial**.
- **30 slides**, in this order:
  1. cover: 3 centred lines, yellow `#FFFF00`, 80 pt bold (`THỨ NĂM TUẦN II / MÙA VỌNG / NĂM B`)
  2. Nhập lễ: heading `NHẬP LỄ: TRỜI CAO` (yellow, bold, 40 pt, separate text box at the top
     left), then ĐK (2 slides) → 1 (2) → ĐK (2)
  3. separator: full-slide picture (parish "Năm Mục Vụ 2026" logo on white, 1500 × 842 px)
  4. Đáp ca: `Đáp ca: Tv 144` in yellow, response in white
  5. Alleluia: one slide, white text, `Alleluia! Alleluia!` and the final `Alleluia!` in yellow
  6. separator → Dâng lễ (heading, 1 (2) → ĐK (2): only verse 1 is sung on Thursday)
  7. separator → Hiệp lễ (1 (2) → ĐK → PK2 (2) → ĐK → PK3 (2) → ĐK)
  8. separator → Kết lễ (starts with the chorus: ĐK → 1 (2) → ĐK). No separator at the end.
- **Lyrics**: Arial bold, white, 72–80 pt (Đáp ca 88 pt), justified, character spacing −3 pt on
  most slides; choruses bold italic; the label repeated on continuation slides; text boxes nearly
  full width (13.33 − 2 × ~0.2 in) at the top of the slide.
- **No separator between Đáp ca and Alleluia.**
- Headings vary between 28 and 40 pt by hand; the template uses 40 pt and shrinks only when a
  long title would need a second line.
- Since `THU_NAM_v2` the file is called `THỨ 5.pptx` (it was `THỨ NĂM.pptx`); since `THU_NAM_v4`
  it is named after the week like the reference (`Thứ Năm 1B MV.pptx`), and the cover lines are
  filled from the week given in the form.

## 9. Analysis of the CN reference ("CN 1B MV (15h).pptx")

- Same format and colours. **47 slides**, three masters (slides pasted from older files) with the
  same blue background.
- **Cover**: a picture made for that Sunday (`CHÚA NHẬT I MÙA VỌNG NĂM B · Các con hãy tỉnh thức`),
  so it cannot be generated. Since `CN_v2` the first slide is left empty (no text, no note); the
  week's picture can be uploaded in the form and becomes its background.
- The reference also has a separator between Đáp ca and Alleluia and smaller headings (36, 32,
  25 pt). Since `CN_v2` the choir uses one layout for both days: the CN template is the Thursday
  template with an empty first slide (`cn.py`: `replace(THU_NAM, …, cover=Cover(lines=(), …))`)
  and 40 pt headings. Since `CN_v4` the separator between Đáp ca and Alleluia is back on Sunday
  (`_separator_before_alleluia` in `cn.py`); on Thursday they still follow each other.
- On Sunday all verses are sung (Dâng lễ: 1, ĐK, 2, ĐK, 3, ĐK, 4, ĐK, each 2 slides), while the
  Thursday deck used only verse 1 of the same song. The song keeps one stored sequence; a week
  that sings it differently chooses its own order in the form (**Thứ tự hát**, section 6).
- Text oddities to normalise on import: `ÐK` written with U+00D0 (Icelandic eth),
  non-breaking spaces after labels (`1. `), a second chorus slide without label and without
  italics.

## 10. Recommended PowerPoint library

| Option | For | Against |
|---|---|---|
| **python-pptx** (chosen) | Same language and process as the server; writes real, editable text boxes; full access to the XML for details (character spacing, `vi-VN`, colour map); mature, MIT | No text measuring (solved by `fit.py`); no rendering |
| PptxGenJS | Good API, popular | Needs Node.js on the server next to Python, a second runtime to deploy and secure |
| Open XML SDK (.NET) | Official, complete | A .NET runtime; same measuring problem |
| Aspose.Slides | Measures and renders | Commercial licence, heavy |
| LibreOffice headless | Can convert/render | Large install; its layout differs from PowerPoint; only useful for previews, not needed |
| Filling a hand-made template.pptx | Designers can edit the look | Brittle slide copying; the templates here are simple enough to describe in configuration |

python-pptx writes standard Office Open XML that Microsoft PowerPoint opens without repair
(checked with PowerPoint and with a schema validator).

## 11. Template configuration structure

A template is data (`templates/base.py` defines the shape; `thu_nam.py` and `cn.py` the values),
read by the one engine:

```python
PresentationTemplate(
    id="THU_NAM", version="THU_NAM_v4", day_name="Thứ Năm", title="Thứ Năm",
    structure=(COVER, "nhap_le", SEPARATOR, "dap_ca", "alleluia", SEPARATOR,
               "dang_le", SEPARATOR, "hiep_le", SEPARATOR, "ket_le"),
    background="002060",
    heading=TextStyle(size=40, min_size=28, color="FFFF00", align="left"),
    lyrics=TextStyle(size=80, min_size=72, color="FFFFFF", char_spacing=-3),
    psalm=TextStyle(size=80, min_size=72, color="FFFFFF"),
    alleluia=TextStyle(size=80, min_size=72, color="FFFFFF", char_spacing=-3),
    alleluia_highlight="FFFF00",
    alleluia_opening="Alleluia! Alleluia!", alleluia_closing="Alleluia!",
    cover=Cover(lines=("THỨ NĂM TUẦN {week}", "{season}", "NĂM {year}"), style=..., note="…"),
    separator=Separator(image="separator.png", background="FFFFFF"),
    # defaults: 16:9 size, margins, text box insets, chorus_italic, label_on_every_slide
)
```

- `day_name` starts the usual file name, followed by the week (`liturgy.py`: seasons, roman
  numerals, `deck_name`).
- `cn.py` is `THU_NAM` with another id, version, day name, an empty cover and a separator before
  Alleluia, so a change to the Thursday template applies to both days.
- Changing a colour, size, the section order or where separators go is a one-line change in the
  template file. A visual change bumps the version (`THU_NAM_v4`); every generated file records
  the version that produced it.
- The separator picture is `assets/separator.png`; a file with the same name in
  `DATA_DIR/presentation/` replaces it without a code change (the logo changes with the pastoral
  year).

## 12. Validation rules

**Presentation lyrics** (on save; errors point at the field):
- at least one verse or the chorus; at most 30 verses; verse ids `verse_<n>`, unique; chorus id `chorus`
- label: up to 20 characters (no trailing `.`/`:`; they are added when shown)
- 1–30 slides per block; each slide 1–1,000 characters and at most 12 lines after cleaning
- sequence: 1–60 items, each the id of an existing block; at most 200 slides in total
- text is cleaned the same way as on import (NFC, spaces, line breaks kept)

**Weekly input**: song ids must exist; an order of the week ("Thứ tự hát") is at most 60 block
ids of at most 40 characters for each song place, and at most 200 slides once resolved; Đáp ca
reference ≤ 200 characters; Đáp ca and Alleluia
text ≤ 3,000 characters and 40 lines. The input is saved by the Create buttons, and only once it is
complete (below).

**Before generating**: the four songs are chosen and each has presentation lyrics; Đáp ca text and
Alleluia text are not empty (the reference is optional). Otherwise nothing is generated and the
form shows which fields to fix.

**Import**: `.pptx` only (checked by content, not by name), ≤ 40 MB, at least one slide with text.

**File name**: at most 100 characters after cleaning; `\ / : * ? " < > |` become `-`, control
characters are dropped, a final `.pptx` is ignored, Windows device names (`CON`, `NUL`, …) get `_`.

**First-slide picture**: JPEG, PNG or WEBP decoded by Pillow (checked by content), ≤ 20 MB and
60 megapixels, at least 16 px after cropping; anything else is refused with "không phải ảnh hợp lệ".

## 13. Security considerations

- **Admins only** for everything new that changes data or produces official files: importing old
  decks, editing lyrics and sequences, the weekly form, generating, downloading generated decks and
  the history. Checked on the server for every request (`AdminUser` dependency), not only hidden in
  the UI. Members can read a song's lyrics on its page.
- All changing requests need the existing CSRF header; sessions stay HttpOnly cookies.
- **Uploads**: content sniffed (ZIP + `ppt/presentation.xml`), size limit enforced while reading,
  zip-bomb limits, hardened XML parsing, no media decoded, nothing from the file is ever executed or
  stored (the file is discarded after parsing).
- **First-slide pictures** (admins only): size limit per request, decoded only as JPEG/PNG/WEBP
  with a pixel limit (decompression bombs), then re-encoded as a new JPEG: metadata (EXIF, GPS)
  and anything else in the original file is not kept. Stored as private objects
  (`presentation-images/<32 hex>.jpg`) and shown only through an admin-only endpoint.
- **Storage**: generated files are private objects under random names (`presentations/<32 hex>.pptx`)
  in the existing storage (local folder or private S3 bucket). Downloads go through a permission
  check; with S3 the browser gets a link that expires in an hour. Storage credentials stay in server
  environment variables and are never sent to the browser or written into files.
- Generated files contain no personal data in their document properties (author is "Thánh Ca Hub").
- Every change is written to the activity log (lyrics added/updated/cleared, decks generated, a
  draft whose input changed, a week deleted) in the same transaction.

## 14. MVP implementation phases

1. **Rendering engine and templates**: text measuring and fitting, the two templates, the engine,
   checked by rendering in PowerPoint against the references.
2. **Lyrics data model**: migration, validation, `PUT/DELETE /api/songs/{id}/lyrics`, lyrics in
   song details, "has lyrics" in the library; tests.
3. **Weekly input and generation**: weekly records, generation with per-file results and retry,
   storage, downloads, history; tests (including failure and retry).
4. **Legacy import**: parser, endpoint, review data; tests with generated sample decks.
5. **Web app**: library badges, song page card, lyrics editor with import review, Tạo PowerPoint
   page with history, navigation, both languages; tests.
6. **QA and docs**: generated decks opened and rendered in PowerPoint, schema-validated; README and
   architecture updated.

Later: one flow for both days (`THU_NAM_v2`, `CN_v2`: one deck per click, a file name, a
first-slide picture); the ZIP of both decks was removed with it.

Later still: the week of the liturgical year typed in the form (`THU_NAM_v4`, `CN_v4`): the file
names and the Thursday title; a separator before Alleluia on Sunday.

Not built (as specified): liturgical calendar (the week is typed, not computed), AI covers,
playlists, AI verse selection, OCR from PDF, automatic lyric rewriting, a visual template editor,
version control of decks.
