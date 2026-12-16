"""Rules for uploaded sheet-music files (the web app checks the same limits before uploading)."""

from __future__ import annotations

import re
import secrets
import unicodedata

PDF_MIME_TYPE = "application/pdf"
IMAGE_MIME_TYPES = ("image/jpeg", "image/png", "image/webp")
PPTX_MIME_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", PDF_MIME_TYPE: "pdf"}

# Phones downsize large photos before uploading; these limits leave plenty of room.
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_PDF_BYTES = 25 * 1024 * 1024
# Upper bound for a whole upload request (file plus form fields).
MAX_UPLOAD_REQUEST_BYTES = MAX_PDF_BYTES + 1024 * 1024
# A picture for the first slide of a weekly deck (one file per request).
MAX_IMAGE_REQUEST_BYTES = MAX_IMAGE_BYTES + 1024 * 1024
# Old PowerPoint files imported for their lyrics (read, never stored).
MAX_IMPORT_BYTES = 40 * 1024 * 1024
MAX_IMPORT_REQUEST_BYTES = MAX_IMPORT_BYTES + 1024 * 1024

# Song files, generated weekly decks, and the pictures of their first slide.
STORAGE_KEY = re.compile(
    r"songs/[0-9a-f]{32}\.(?:jpg|png|webp|pdf)|presentations/[0-9a-f]{32}\.pptx|presentation-images/[0-9a-f]{32}\.jpg"
)


def max_bytes(file_type: str) -> int:
    return MAX_PDF_BYTES if file_type == "pdf" else MAX_IMAGE_BYTES


def sniff_mime_type(head: bytes) -> str | None:
    """The real type of a file from its first bytes; the name and the browser's claim are not trusted."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    # PDF readers accept the header anywhere in the first kilobyte.
    if b"%PDF-" in head[:1024]:
        return PDF_MIME_TYPE
    return None


def new_storage_key(mime_type: str) -> str:
    return f"songs/{secrets.token_hex(16)}.{EXTENSIONS[mime_type]}"


def new_presentation_key() -> str:
    return f"presentations/{secrets.token_hex(16)}.pptx"


def new_cover_image_key() -> str:
    return f"presentation-images/{secrets.token_hex(16)}.jpg"


def clean_file_name(name: str | None, fallback: str) -> str:
    """The name shown to people (and used for downloads): no folders, no control characters."""
    name = unicodedata.normalize("NFC", name or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(char for char in name if unicodedata.category(char)[0] != "C").strip(" .")
    return name[:255] or fallback


def format_megabytes(size: int) -> str:
    return f"{size // (1024 * 1024)} MB"
