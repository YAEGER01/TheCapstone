"""Central secure-upload validator (single choke point for all file uploads).

Enforces, in order:
  1. size cap (default 10 MiB, per-call override)
  2. extension allow-list + blocked-executable deny-list
  3. sanitized storage name (no ../, no client path, uuid suffix -> no overwrite)
  4. magic-byte sniffing (never trust ``content_type``) + Pillow verify for images
  5. sha256 content hash + normalized image hash for duplicate detection
     (same image with different filename/metadata still matches)
  6. duplicate rejection (409) against existing archives/proofs/evidence

Usage:
    from core_system.secure_upload import validate_and_store, SecureUploadError
    try:
        saved = validate_and_store(request.FILES["file"], subdir="documents")
    except SecureUploadError as exc:
        return JsonResponse({"ok": False, "error": exc.message}, status=exc.status)
"""
from __future__ import annotations

import hashlib
import uuid
from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.utils import timezone
from django.utils.text import slugify


class SecureUploadError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


# Generic office/document/media set. Executables / scripts are never allowed.
ALLOWED_EXTENSIONS = frozenset({
    "jpg", "jpeg", "png", "webp", "gif",
    "pdf",
    "doc", "docx", "xls", "xlsx", "csv", "txt",
})
ALLOWED_IMAGE_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "webp", "gif"})

BLOCKED_EXTENSIONS = frozenset({
    "exe", "dll", "bat", "cmd", "ps1", "sh", "php", "py", "js",
    "html", "htm", "svg", "swf", "jar", "msi", "com", "scr",
    "vbs", "wsf", "hta", "svgz", "xhtml",
})

DEFAULT_MAX_BYTES = 10 * 1024 * 1024  # 10 MiB


def _sniff_kind(data: bytes) -> str:
    """Return 'jpeg'|'png'|'gif'|'webp'|'pdf'|'zip'|'' from magic bytes."""
    if len(data) < 4:
        return ""
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and len(data) >= 12 and data[8:12] == b"WEBP":
        return "webp"
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:4] == b"PK\x03\x04":
        return "zip"
    return ""


_EXT_TO_KINDS = {
    "jpg": {"jpeg"}, "jpeg": {"jpeg"},
    "png": {"png"}, "gif": {"gif"}, "webp": {"webp"},
    "pdf": {"pdf"},
    # Office Open XML + legacy + csv/txt are ZIP/plaintext; sniff is advisory
    # (validated by extension + size, not full parse) to avoid false rejects.
    "docx": {"zip"}, "xlsx": {"zip"},
    "doc": {""}, "xls": {""}, "csv": {""}, "txt": {""},
}

_EXT_TO_MIME = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg",
    "png": "image/png", "webp": "image/webp", "gif": "image/gif",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "doc": "application/msword", "xls": "application/ms-excel",
    "csv": "text/csv", "txt": "text/plain",
}


def sanitize_storage_name(original_name: str, ext: str) -> str:
    stem = Path(original_name or "file").name  # strip any client path / ../
    stem = Path(stem).stem
    slug = (slugify(stem) or "file")[:60]
    return f"{slug}_{uuid.uuid4().hex[:12]}.{ext}"


def normalized_image_hash(data: bytes) -> str:
    """Metadata-insensitive image fingerprint: EXIF-stripped, RGB, 32px hash.

    Same photo re-saved with a different filename / EXIF / quality still
    matches, which is exactly the "same image by content, not name" rule.
    Falls back to raw sha256 when Pillow cannot decode.
    """
    try:
        from PIL import Image

        img = Image.open(BytesIO(data))
        img = img.convert("RGB")
        img.thumbnail((64, 64), Image.LANCZOS)
        # Downscale further to a fixed grid for stability across re-encodes.
        small = img.resize((32, 32), Image.LANCZOS)
        buf = BytesIO()
        small.save(buf, format="JPEG", quality=70)
        return hashlib.sha256(b"imgnorm:" + buf.getvalue()).hexdigest()
    except Exception:
        return hashlib.sha256(b"raw:" + data).hexdigest()


def verify_image_bytes(data: bytes, ext: str) -> None:
    """Pillow verify (no fallback-to-original). Raises SecureUploadError."""
    try:
        from PIL import Image

        with Image.open(BytesIO(data)) as img:
            img.verify()  # detects truncated / polyglot payloads
        # verify() closes the image; reopen to confirm it decodes fully.
        with Image.open(BytesIO(data)) as img2:
            img2.load()
    except ImportError:
        raise SecureUploadError("Image validation unavailable (Pillow missing).", status=500)
    except Exception:
        raise SecureUploadError(
            f"File claims to be .{ext} but image data is invalid or corrupted.",
            status=400,
        )


def find_duplicate_upload(content_sha256: str, norm_sha256: str = "") -> tuple[str, str]:
    """Return (location, kind) of an existing duplicate, or ('', '') if unique.

    kind is 'exact' for identical bytes or 'normalized' for a visually
    identical image (re-saved with different bytes/metadata).

    Checks the central UploadFingerprint registry first, then every legacy
    table that stores an upload hash so the same bytes cannot be archived
    twice under a different name.
    """
    try:
        from core_system.models import (
            Document, FinancialDocumentArchive, MonthlyAssessmentDocument,
            SupportingProof, TransactionVerification, UploadFingerprint,
        )
    except Exception:
        return "", ""
    try:
        if content_sha256:
            # Fast path: central fingerprint registry (exact bytes).
            if UploadFingerprint.objects.filter(content_sha256=content_sha256).exists():
                return "UploadFingerprint", "exact"
            # Legacy exact-hash tables.
            if FinancialDocumentArchive.objects.filter(file_hash=content_sha256).exists():
                return "FinancialDocumentArchive", "exact"
            try:
                if SupportingProof.objects.filter(file_sha256=content_sha256).exists():
                    return "SupportingProof", "exact"
            except Exception:
                pass
            if TransactionVerification.objects.filter(
                evidence_file_hash=content_sha256
            ).exists():
                return "TransactionVerification evidence", "exact"
            try:
                if Document.objects.filter(content_sha256=content_sha256).exists():
                    return "Document repository", "exact"
            except Exception:
                pass
            try:
                if MonthlyAssessmentDocument.objects.filter(content_sha256=content_sha256).exists():
                    return "MonthlyAssessmentDocument", "exact"
            except Exception:
                pass
        if norm_sha256:
            # Normalized image match: visually identical image, different bytes.
            try:
                if UploadFingerprint.objects.filter(norm_sha256=norm_sha256).exists():
                    return "UploadFingerprint", "normalized"
            except Exception:
                pass
            try:
                if MonthlyAssessmentDocument.objects.filter(norm_sha256=norm_sha256).exists():
                    return "MonthlyAssessmentDocument", "normalized"
            except Exception:
                pass
    except Exception:
        return "", ""
    return "", ""


def validate_and_store(
    uploaded_file,
    *,
    subdir: str = "secure_uploads",
    allowed_extensions=None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    check_duplicate: bool = True,
) -> dict:
    """Validate + store. Returns dict with stored_name/sha256/norm/size/ext/mime."""
    if uploaded_file is None:
        raise SecureUploadError("No file uploaded.", status=400)

    size = getattr(uploaded_file, "size", None)
    if size is not None and size is not None and size > max_bytes:
        raise SecureUploadError(
            f"File too large ({size / 1048576:.1f} MB). Limit is {max_bytes // 1048576} MB.",
            status=400,
        )
    if size == 0:
        raise SecureUploadError("Empty file.", status=400)

    original_name = getattr(uploaded_file, "name", "") or "file"
    # os.path.basename equivalent without importing os at call sites; also
    # defeats "..\..\evil.exe" and absolute client paths.
    safe_base = Path(original_name).name
    ext = Path(safe_base).suffix.lower().lstrip(".")

    allowed = set(allowed_extensions) if allowed_extensions else set(ALLOWED_EXTENSIONS)
    if not ext or ext in BLOCKED_EXTENSIONS or ext not in allowed:
        raise SecureUploadError(
            f"File type .{ext or '?'} is not allowed. Allowed: {', '.join(sorted(allowed))}.",
            status=400,
        )

    # Read with hard cap (protects against lying .size).
    chunks = []
    total = 0
    for chunk in uploaded_file.chunks():
        total += len(chunk)
        if total > max_bytes:
            raise SecureUploadError(
                f"File too large. Limit is {max_bytes // 1048576} MB.", status=400
            )
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise SecureUploadError("Empty file.", status=400)

    kind = _sniff_kind(data)
    expected = _EXT_TO_KINDS.get(ext, set())
    if expected and "" not in expected and kind not in expected:
        raise SecureUploadError(
            f"File content does not match its .{ext} extension "
            f"(detected: {kind or 'unknown'}). Upload rejected.",
            status=400,
        )

    norm_sha = ""
    if ext in ALLOWED_IMAGE_EXTENSIONS:
        verify_image_bytes(data, ext)
        norm_sha = normalized_image_hash(data)

    content_sha256 = hashlib.sha256(data).hexdigest()

    if check_duplicate:
        # Exact-byte or visually identical duplicate anywhere.
        dup_location, dup_kind = find_duplicate_upload(content_sha256, norm_sha)
        if dup_location:
            if dup_kind == "normalized":
                raise SecureUploadError(
                    "Duplicate image: identical or visually identical image already exists "
                    f"in {dup_location} (matched by image content, not filename). "
                    "Re-upload blocked.",
                    status=409,
                )
            raise SecureUploadError(
                f"Duplicate file: identical content already exists in {dup_location} "
                "(same file hash). Re-upload blocked.",
                status=409,
            )

    stored_name = sanitize_storage_name(safe_base, ext)
    date_prefix = timezone.now().strftime("%Y%m%d")
    rel_path = f"{subdir.strip('/')}/{date_prefix}_{stored_name}"
    saved = default_storage.save(rel_path, ContentFile(data))

    # Register the fingerprint so future uploads of the same bytes / image are
    # blocked at the registry level before any record commits. get_or_create
    # keeps this idempotent: a concurrent double-store of the same bytes simply
    # reuses the existing row instead of raising an IntegrityError.
    from core_system.models import UploadFingerprint

    UploadFingerprint.objects.get_or_create(
        content_sha256=content_sha256,
        defaults={
            "norm_sha256": norm_sha or None,
            "stored_path": rel_path,
            "source": subdir,
        },
    )

    try:
        uploaded_file.seek(0)
    except Exception:
        pass

    return {
        "stored_name": saved,
        "sha256": content_sha256,
        "norm_sha256": norm_sha,
        "size": len(data),
        "ext": ext,
        "mime": _EXT_TO_MIME.get(ext, "application/octet-stream"),
        "original_name": safe_base,
    }
