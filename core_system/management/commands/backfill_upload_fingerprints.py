"""Backfill the UploadFingerprint registry from existing stored files.

Scans SupportingProof, FinancialDocumentArchive, TransactionVerification
evidence files, Document, MonthlyAssessmentDocument, and BylawsFile binary
rows, computes the raw SHA-256 and (for images) the normalized image hash,
and inserts UploadFingerprint rows so existing files are represented in the
registry.

Idempotent: rows are created with get_or_create on content_sha256, so re-running
is safe. Supports --dry-run and --limit.
"""
import hashlib
import os
from pathlib import Path

from django.conf import settings
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand

from core_system.models import (
    BylawsFile,
    Document,
    FinancialDocumentArchive,
    MonthlyAssessmentDocument,
    SupportingProof,
    TransactionVerification,
    UploadFingerprint,
)
from core_system.secure_upload import normalized_image_hash

MEDIA_ROOT = getattr(settings, "MEDIA_ROOT", "")
IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "gif"}

WRITTEN = 0
SKIPPED = 0
SEEN = set()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _ext_of(name: str) -> str:
    return Path(name or "").suffix.lower().lstrip(".")


def _read_storage_name(name: str):
    """Read bytes for a default_storage-backed file name, or None."""
    if not name:
        return None
    try:
        if default_storage.exists(name):
            with default_storage.open(name, "rb") as handle:
                return handle.read()
    except Exception:
        pass
    try:
        path = default_storage.path(name)
        if os.path.exists(path):
            with open(path, "rb") as handle:
                return handle.read()
    except Exception:
        pass
    return None


def _read_path(value: str):
    """Read bytes from an absolute or MEDIA_ROOT-relative path, or None."""
    if not value:
        return None
    candidates = []
    p = Path(value)
    if p.is_absolute():
        candidates.append(str(p))
    candidates.append(str(Path(MEDIA_ROOT) / value))
    candidates.append(str(Path(MEDIA_ROOT) / "reports" / p.name))
    for cand in candidates:
        try:
            if os.path.exists(cand):
                with open(cand, "rb") as handle:
                    return handle.read()
        except OSError:
            continue
    return None


def _register(content_sha: str, norm_sha, stored_path: str, source: str, dry_run: bool) -> bool:
    """Register one fingerprint. Returns True if a row was (or would be) created."""
    global WRITTEN, SKIPPED
    if content_sha in SEEN:
        return False
    SEEN.add(content_sha)
    if dry_run:
        WRITTEN += 1
        return True
    try:
        UploadFingerprint.objects.get_or_create(
            content_sha256=content_sha,
            defaults={
                "norm_sha256": norm_sha,
                "stored_path": stored_path[:500],
                "source": source[:100],
            },
        )
        WRITTEN += 1
        return True
    except Exception:
        SKIPPED += 1
        return False


def _process(data: bytes, stored_path: str, source: str, dry_run: bool, is_image: bool) -> None:
    if not data:
        return
    content_sha = _sha256_bytes(data)
    norm_sha = normalized_image_hash(data) if is_image else None
    _register(content_sha, norm_sha, stored_path, source, dry_run)


class Command(BaseCommand):
    help = "Backfill UploadFingerprint rows from existing stored upload files."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Compute and report fingerprints without writing rows.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Maximum number of fingerprint rows to (re)register.",
        )

    def handle(self, *args, **options):
        global WRITTEN, SKIPPED
        dry_run = options["dry_run"]
        limit = options["limit"]
        mode = "dry run" if dry_run else "live"

        remaining = limit

        def decr():
            nonlocal remaining
            if remaining is None:
                return True
            if remaining <= 0:
                return False
            remaining -= 1
            return True

        # --- SupportingProof (FileField) ---
        for proof in SupportingProof.objects.exclude(file="").exclude(file__isnull=True).iterator():
            if not decr():
                break
            data = _read_storage_name(proof.file.name)
            _process(
                data,
                proof.file.name,
                "supporting_proof",
                dry_run,
                is_image=_ext_of(proof.file_name) in IMAGE_EXTENSIONS,
            )
            if data is None:
                self.stdout.write(
                    self.style.WARNING(f"Skipped SupportingProof #{proof.proof_id_PK}: file not on disk")
                )
                SKIPPED += 1

        # --- FinancialDocumentArchive (file_path char) ---
        for archive in FinancialDocumentArchive.objects.exclude(file_path="").exclude(file_path__isnull=True).iterator():
            if not decr():
                break
            data = _read_path(archive.file_path)
            _process(
                data,
                archive.file_path,
                "financial_document_archive",
                dry_run,
                is_image=_ext_of(getattr(archive, "file_name", "") or archive.file_path) in IMAGE_EXTENSIONS,
            )
            if data is None:
                self.stdout.write(
                    self.style.WARNING(f"Skipped FinancialDocumentArchive #{archive.document_id_PK}: file not on disk")
                )
                SKIPPED += 1

        # --- TransactionVerification evidence files ---
        for tv in TransactionVerification.objects.exclude(evidence_file_path="").exclude(evidence_file_path__isnull=True).iterator():
            if not decr():
                break
            data = _read_path(tv.evidence_file_path)
            _process(
                data,
                tv.evidence_file_path,
                "transaction_verification",
                dry_run,
                is_image=_ext_of(tv.evidence_file_path) in IMAGE_EXTENSIONS,
            )
            if data is None:
                self.stdout.write(
                    self.style.WARNING(f"Skipped TransactionVerification #{tv.verification_id}: evidence file not on disk")
                )
                SKIPPED += 1

        # --- Document (file_path char) ---
        for doc in Document.objects.exclude(file_path="").exclude(file_path__isnull=True).iterator():
            if not decr():
                break
            data = _read_path(doc.file_path)
            _process(
                data,
                doc.file_path,
                "document",
                dry_run,
                is_image=_ext_of(doc.file_name) in IMAGE_EXTENSIONS,
            )
            if data is None:
                self.stdout.write(
                    self.style.WARNING(f"Skipped Document #{doc.document_id_PK}: file not on disk")
                )
                SKIPPED += 1

        # --- MonthlyAssessmentDocument (image/FileField) ---
        for adoc in MonthlyAssessmentDocument.objects.exclude(image="").exclude(image__isnull=True).iterator():
            if not decr():
                break
            data = _read_storage_name(adoc.image.name)
            _process(
                data,
                adoc.image.name,
                "monthly_assessment_document",
                dry_run,
                is_image=_ext_of(getattr(adoc, "image", None) and adoc.image.name) in IMAGE_EXTENSIONS,
            )
            if data is None:
                self.stdout.write(
                    self.style.WARNING(f"Skipped MonthlyAssessmentDocument #{adoc.document_id_PK}: image not on disk")
                )
                SKIPPED += 1

        # --- BylawsFile binary rows (file_data in DB) ---
        for bylaw in BylawsFile.objects.exclude(file_data__isnull=True).iterator():
            if not decr():
                break
            data = bytes(bylaw.file_data) if bylaw.file_data else None
            _process(
                data,
                f"bylaws_file/{bylaw.bylaws_file_id_PK}",
                "bylaws_file",
                dry_run,
                is_image=_ext_of(getattr(bylaw, "file_name", "") or "") in IMAGE_EXTENSIONS,
            )
            if data is None:
                self.stdout.write(
                    self.style.WARNING(f"Skipped BylawsFile #{bylaw.bylaws_file_id_PK}: no binary data")
                )
                SKIPPED += 1

        action = "would register" if dry_run else "registered"
        self.stdout.write(
            self.style.SUCCESS(
                f"Backfill ({mode}): {action}={WRITTEN}, skipped_missing={SKIPPED}, unique_seen={len(SEEN)}."
            )
        )
