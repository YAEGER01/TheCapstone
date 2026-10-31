# IT Expert Critique Remediation Plan

Status: Not started
Last updated: 2026-10-26
Project: CAUFASYSTEM

## Purpose

Track the fixes for the IT expert's critique:

1. Duplicate/re-saved proof images can still be recorded, including monthly dues.
2. Unfiled-aid notifications are per-row only; no bulk select/notify.
3. Dues reminders do not reliably filter to unpaid members for the selected month and only select the visible page.
4. Superadmin can manage only three bootstrap accounts; there is no account/role manager.
5. Caching exists for static assets/templates, but not for expensive dashboard aggregates.

## Confirmed Scope Decisions

- [x] Superadmin scope: account/role manager, not full RBAC.
- [x] Dues reminder scope: Monthly Dues Compliance table, not the older department modal.
- [x] Duplicate scope: global exact-byte + normalized-image matching.
- [x] Dues duplicate result: block the whole dues entry and return `409`, not a generic `500`.
- [x] Keep the older department-detail reminder flow unchanged for this pass.
- [x] Role capability matrix is read-only; enforcement remains the existing `require_role(...)` guards.
- [x] Use a central upload fingerprint registry rather than adding normalized-hash columns to every upload model.
- [x] Use a short-TTL server-side cache for dashboard JSON; never cache authenticated HTML or proof files.

## Confirmed Root Causes

- [x] `SupportingProof` stores only `file_sha256`; there is no normalized image hash on the model (`core_system/models.py:708`, `:739`).
- [x] `_link_proof_to_record()` stores only `saved["sha256"]` (`core_system/shared_view_utils.py:215`).
- [x] `find_duplicate_upload()` accepts `norm_sha256` but does nothing with it (`core_system/secure_upload.py:144`, `:175`).
- [x] `validate_and_store()` calls `find_duplicate_upload(content_sha256)` without the normalized hash (`core_system/secure_upload.py:251`).
- [x] The `"imgnorm:"` Document check has no writer (`core_system/secure_upload.py:270`).
- [x] `member_claim_upload_proof()` creates `SupportingProof` directly and hashes after saving, bypassing the central uploader (`core_system/member_views.py:1653`, `:1712`).
- [x] `_process_monthly_dues_entry()` uses `transaction.atomic()` but does not catch `SecureUploadError`; exact duplicates become unhandled `500`s, while normalized duplicates pass (`core_system/treasurer_views.py:3109`, `:3200`, `:3268`).
- [x] `Document` has only `content_sha256`; `MonthlyAssessmentDocument` has both `content_sha256` and `norm_sha256` (`core_system/models.py:1892`, `:1933`, `:2495-2511`).
- [x] Some President/Secretary document upload paths write raw files and bypass `validate_and_store`, so a global claim requires auditing those paths.
- [x] The compliance table has a 10-row page and select-all only checks the visible page (`static/js/Auditor/deduction_compliance.js:175`, `:330`).
- [x] Clicking a department pre-selects only the visible page's unpaid checkboxes (`static/js/Auditor/deduction_compliance.js:212-216`).
- [x] The member table shows all members, not only unpaid members (`static/js/Auditor/deduction_compliance.js:185-208`).
- [x] The unfiled-aid table has six columns and no checkboxes (`templates/website/Auditor/auditor_dashboard.html:7360`).
- [x] The unfiled-aid API is single-item only (`core_system/auditor_views.py:3625`).
- [x] Superadmin manages only three bootstrap accounts (`core_system/views.py:58`, `:222`, `:307`, `:439`).
- [x] President has a full officer manager, but it is President-only (`core_system/president_views.py:3748`).
- [x] Redis/WhiteNoise/template caching exists, but no dashboard aggregate/view caching was found.
- [x] `NoCacheMiddleware` only applies in DEBUG (`core_system/middleware.py:37`); the `urls.py:32` no-cache header is specifically for `sw.js`.

## Phase 1 — Upload Integrity and Duplicate Blocking

Goal: reject exact and visually identical re-saved images globally, before any dues/proof record commits.

### Tasks

- [ ] Add `UploadFingerprint` model in `core_system/models.py`.
  - [ ] `content_sha256`: 64 chars, unique, indexed.
  - [ ] `norm_sha256`: 64 chars, blank/null allowed, indexed.
  - [ ] `stored_path`: 500 chars.
  - [ ] `source`: 100 chars.
  - [ ] `created_at`: auto timestamp.
- [ ] Create migration `0173_uploadfingerprint.py`.
- [ ] Update `core_system/secure_upload.py`.
  - [ ] `find_duplicate_upload(content_sha256, norm_sha256)` checks the fingerprint registry.
  - [ ] Check legacy exact hashes in `FinancialDocumentArchive`, `SupportingProof`, `TransactionVerification`, `Document`, and `MonthlyAssessmentDocument`.
  - [ ] Check normalized hashes in `UploadFingerprint` and `MonthlyAssessmentDocument.norm_sha256`.
  - [ ] Remove or retire the dead `"imgnorm:"` branch.
  - [ ] `validate_and_store()` passes `norm_sha` into duplicate detection.
  - [ ] Register a fingerprint after a successful save.
  - [ ] On a unique-constraint race, delete the newly stored file and raise `SecureUploadError(..., status=409)`.
  - [ ] Keep `saved["norm_sha256"]` in the return dict.
  - [ ] Make the duplicate message say "identical or visually identical image" for normalized matches.
- [ ] Update `_link_proof_to_record()` in `core_system/shared_view_utils.py`.
  - [ ] Return the created `SupportingProof`.
  - [ ] Keep re-raising `SecureUploadError` with its original status.
- [ ] Refactor `member_claim_upload_proof()` in `core_system/member_views.py`.
  - [ ] Remove the direct `SupportingProof` save.
  - [ ] Use `_link_proof_to_record()` so validation, hashing, fingerprinting, and row signature are centralized.
  - [ ] Catch `SecureUploadError` and return `proof_upload_blocked_response()` with `table` set to the claim type.
  - [ ] Return `409` for duplicates and `400` for invalid files.
- [ ] Update `_process_monthly_dues_entry()` in `core_system/treasurer_views.py`.
  - [ ] Wrap each atomic dues block in `try/except SecureUploadError`.
  - [ ] Return `proof_upload_blocked_response()` on failure.
  - [ ] Ensure dues, `TransactionVerification`, and `SupportingProof` all roll back.
  - [ ] Keep the existing duplicate-month check behavior.
- [ ] Audit member-side monthly dues proof handling.
  - [ ] Ensure failure removes/rolls back the dues record.
  - [ ] Prefer `transaction.atomic()` over manual deletion where practical.
- [ ] Add management command `backfill_upload_fingerprints`.
  - [ ] Scan `SupportingProof`.
  - [ ] Scan `FinancialDocumentArchive`.
  - [ ] Scan `TransactionVerification` evidence files.
  - [ ] Scan `Document`.
  - [ ] Scan `MonthlyAssessmentDocument`.
  - [ ] Scan `BylawsFile` binary rows.
  - [ ] Compute raw SHA-256 and normalized image hash from stored content.
  - [ ] Skip missing files with a warning.
  - [ ] Deduplicate by `content_sha256` during backfill.
  - [ ] Support `--dry-run` and `--limit`.
  - [ ] Be idempotent.
- [ ] Audit raw upload paths.
  - [ ] `core_system/president_views.py` document upload/replace.
  - [ ] `core_system/secretary_views.py` document upload/replace.
  - [ ] Any other `request.FILES` handler that saves directly without `validate_and_store`.
  - [ ] Route new uploads through `validate_and_store`, or register fingerprints before saving.
  - [ ] Verify `Document.file_path` relative/absolute handling still works through `resolve_document_file()`.
- [ ] Add tests.
  - [ ] Exact duplicate blocked.
  - [ ] Re-saved image with different bytes but same visual content blocked.
  - [ ] Cross-table duplicate blocked (for example archive then dues proof).
  - [ ] Claim proof duplicate blocked.
  - [ ] Monthly dues duplicate returns `409` and leaves no `MonthlyDues` row.
  - [ ] Monthly dues duplicate leaves no `TransactionVerification` row.
  - [ ] Monthly dues duplicate leaves no `SupportingProof` row.
  - [ ] Different image still accepted.
  - [ ] Backfill command is idempotent.
  - [ ] Existing `core_system/tests.py:3593` test still passes.
- [ ] Run migration and backfill.
  - [ ] `python manage.py migrate`
  - [ ] `python manage.py backfill_upload_fingerprints --dry-run`
  - [ ] `python manage.py backfill_upload_fingerprints`

### Acceptance Criteria

- [ ] Uploading the same bytes twice anywhere is blocked with `409`.
- [ ] Uploading a re-saved/visually identical image is blocked with `409`.
- [ ] A blocked dues proof does not leave a dues, verification, or proof row.
- [ ] Claim proof uploads use the same validation and duplicate rules as other proofs.
- [ ] Existing files are represented in the fingerprint registry after backfill.
- [ ] No unhandled `SecureUploadError` reaches the user as a `500`.

## Phase 2 — Dues Compliance Unpaid Filter and Cross-Page Selection

Goal: the compliance table must show/select only unpaid members for the selected month, across all pages.

### Tasks

- [ ] Update `static/js/Auditor/deduction_compliance.js`.
  - [ ] Add `state.selectedNotifyIds = new Set()`.
  - [ ] Add `state.unpaidOnly = false`.
  - [ ] Filter rows by `state.unpaidOnly` when enabled.
  - [ ] Checkbox checked state comes from `selectedNotifyIds`, not only DOM.
  - [ ] Add `mdhmToggleMember(memberId, checked)`.
  - [ ] Change `mdhmToggleAll(master)` to select/clear all unpaid members in the active department/month, not just the visible page.
  - [ ] Compute selected count and outstanding total from the selection set.
  - [ ] Prune selected IDs that no longer match the active department/month.
  - [ ] When a department is clicked, set `unpaidOnly = true`, clear stale selection, and pre-select all unpaid members for that department.
  - [ ] When the department filter is cleared, reset `unpaidOnly = false` and clear selection.
  - [ ] On month change, clear selection.
  - [ ] In `mdhmOpenNotify()`, build the selected list from `selectedNotifyIds`.
  - [ ] Keep the existing server skip for zero-outstanding members.
- [ ] Update `templates/website/Auditor/auditor_dashboard.html`.
  - [ ] Add an "Unpaid only" toggle in the member-status toolbar.
  - [ ] Rename the select-all label to show the unpaid count, for example "Select All Unpaid (N)".
  - [ ] Keep "Send Dues Reminder" and selected-count/total labels.
- [ ] Update `notify_outstanding_members()` in `core_system/monthly_deduction_views.py`.
  - [ ] Keep skipping members with `outstanding <= 0`.
  - [ ] Return explicit sent/skipped counts if not already present.
  - [ ] Reject a missing/invalid `assessment_id` with `400`.
- [ ] Do not change the older department modal in this pass.
- [ ] Add tests.
  - [ ] Paid member included in `member_ids` is skipped.
  - [ ] Unpaid member receives the notification.
  - [ ] Partial member receives the notification.
  - [ ] Selection can include members beyond the first 10-row page.
  - [ ] Changing month clears stale selections.
  - [ ] Department click lists only unpaid members.
- [ ] Bump the `deduction_compliance.js` cache-busting version in `auditor_dashboard.html`.

### Acceptance Criteria

- [ ] The compliance table can show only unpaid members for the selected month.
- [ ] "Select All Unpaid" selects every unpaid member in the active filter, not just the current page.
- [ ] The selected count and outstanding total include all pages.
- [ ] Paid members cannot be selected or notified.
- [ ] The server remains the final guard against notifying paid members.

## Phase 3 — Bulk Notify for Unfiled Aids

Goal: select multiple unfiled aid rows and notify the Treasurer in one action.

### Tasks

- [ ] Update the unfiled-aid table in `templates/website/Auditor/auditor_dashboard.html`.
  - [ ] Add a checkbox column.
  - [ ] Change the header/empty-state `colspan` from 6 to 7.
  - [ ] Add a select-all checkbox in the header.
  - [ ] Add a "Notify Selected (N)" button.
  - [ ] Preserve the existing per-row "Notify Treasurer" button.
  - [ ] Store row payloads in a JS map keyed by `kind:refId`.
  - [ ] Disable bulk notify when nothing is selected.
  - [ ] Clear selection after a successful bulk send or refresh.
  - [ ] Show sent/skipped/failed summary.
- [ ] Refactor `auditor_notify_unfiled_aid()` in `core_system/auditor_views.py`.
  - [ ] Extract a reusable per-item helper.
  - [ ] Keep the existing single-item endpoint contract.
  - [ ] Preserve `AID_FILE_EXPEDITE` notifications.
  - [ ] Preserve fan-out to active Treasurer, President, and Auditor.
  - [ ] Preserve unread dedupe per assessment item.
- [ ] Add `POST /api/auditor/unfiled-aids/notify-bulk/`.
  - [ ] Accept an `items` array, maximum 100.
  - [ ] Validate each item independently.
  - [ ] Return per-item `sent`/`skipped`/`failed` results.
  - [ ] Do not abort valid items because one item is invalid.
  - [ ] Keep Auditor/President-only access; Treasurer remains blocked.
- [ ] Add the route in `core_system/urls.py`.
- [ ] Add tests.
  - [ ] Two valid items notify all target roles.
  - [ ] Duplicate item in one batch is skipped.
  - [ ] Already-unread item is skipped.
  - [ ] Invalid item does not block valid items.
  - [ ] Batch size limit enforced.
  - [ ] Treasurer cannot call bulk notify.
  - [ ] Existing single-item tests in `core_system/tests_aid_expedite.py` still pass.

### Acceptance Criteria

- [ ] Auditor can select multiple unfiled aids and send one bulk notification.
- [ ] Each selected item creates the same notifications as the single-item action.
- [ ] Already-notified items are skipped without failing the batch.
- [ ] Per-row notify still works.
- [ ] No duplicate unread notices are created.

## Phase 4 — Superadmin Account/Role Manager

Goal: give Superadmin a safe account/role manager for all officers without building full RBAC.

### Tasks

- [ ] Add a canonical role module, for example `core_system/roles.py`.
  - [ ] Define managed officer roles.
  - [ ] Define role labels.
  - [ ] Define the read-only capability matrix.
  - [ ] Reuse the role choices in President and Superadmin views.
- [ ] Add a shared account service, for example `core_system/officer_account_service.py`.
  - [ ] Create officer.
  - [ ] Update officer/role/status.
  - [ ] Deactivate/reactivate.
  - [ ] Reset password.
  - [ ] Validate username/email uniqueness.
  - [ ] Validate role/department/term.
  - [ ] Reuse turnover/credential-revocation logic.
  - [ ] Reuse notification helpers.
  - [ ] Reuse audit-trail logging.
- [ ] Add `core_system/superadmin_role_views.py`.
  - [ ] `GET /api/superadmin/officers/`
  - [ ] `POST /api/superadmin/officers/create/`
  - [ ] `POST /api/superadmin/officers/update/`
  - [ ] `POST /api/superadmin/officers/deactivate/`
  - [ ] `POST /api/superadmin/officers/reactivate/`
  - [ ] `POST /api/superadmin/officers/reset-password/`
- [ ] Add routes in `core_system/urls.py`.
- [ ] Add the Role Manager panel to `templates/website/Superadmin/superadmin_dashboard.html`.
  - [ ] Add sidebar submenu item under Account Management.
  - [ ] Add officer table with search/role/status filters.
  - [ ] Add create/edit modal.
  - [ ] Add deactivate/reactivate/reset actions.
  - [ ] Add role capability matrix.
  - [ ] Add PIN prompt/error handling for mutations.
- [ ] Add Superadmin dashboard context data.
  - [ ] Role choices.
  - [ ] Capability matrix.
  - [ ] Departments.
- [ ] Enforce security rules.
  - [ ] `require_role(request, role="Superadmin")`.
  - [ ] `@require_action_pin_view` on mutations.
  - [ ] Never modify the `System` account.
  - [ ] Never deactivate/demote the last active Superadmin.
  - [ ] Never self-deactivate.
  - [ ] Require explicit confirmation when granting the Superadmin role.
  - [ ] Force password change after reset.
  - [ ] Revoke sessions on deactivation/reset.
  - [ ] Keep CSRF protection enabled.
- [ ] Audit every mutation.
  - [ ] Create.
  - [ ] Update/role change.
  - [ ] Deactivate/reactivate.
  - [ ] Password reset.
- [ ] Keep the existing President officer manager behavior compatible.
  - [ ] Extract shared helpers rather than duplicating turnover logic.
  - [ ] Re-run President officer tests.
- [ ] Add tests.
  - [ ] Superadmin can list officers.
  - [ ] Superadmin can create an officer.
  - [ ] Superadmin can update role/status.
  - [ ] Superadmin can deactivate/reactivate.
  - [ ] Superadmin can reset a password.
  - [ ] President cannot access Superadmin endpoints.
  - [ ] Last active Superadmin cannot be deactivated/demoted.
  - [ ] Self-deactivation blocked.
  - [ ] System account protected.
  - [ ] Duplicate username/email rejected.
  - [ ] Actions are audit-logged.
  - [ ] Existing President officer manager tests still pass.

### Acceptance Criteria

- [ ] Superadmin can manage all non-System officer accounts from one screen.
- [ ] Role/status changes are audited.
- [ ] Destructive actions require the action PIN.
- [ ] The last active Superadmin cannot be locked out.
- [ ] The System account cannot be edited.
- [ ] No full RBAC migration was introduced.
- [ ] The capability matrix is visible but informational.

## Phase 5 — Targeted Dashboard Caching

Goal: reduce repeated expensive dashboard queries without serving stale or sensitive data.

### Tasks

- [ ] Add `core_system/cache_utils.py`.
  - [ ] Version key helper.
  - [ ] Version bump helper.
  - [ ] Key builder with namespace/version/filters.
  - [ ] JSON cache get/set helper.
- [ ] Add a settings value for dashboard TTL.
  - [ ] Default 30 seconds.
  - [ ] Environment-configurable.
  - [ ] Allow `0` to disable caching.
- [ ] Cache the monthly dues compliance heatmap.
  - [ ] Key includes assessment ID.
  - [ ] Cache the JSON payload.
  - [ ] Keep authenticated response headers `no-store`.
- [ ] Cache the auditor compliance heatmap.
  - [ ] Key includes month, year, payment type, and payment status.
  - [ ] Keep authenticated response headers `no-store`.
- [ ] Invalidate on writes with `transaction.on_commit`.
  - [ ] Monthly dues create/approve/reject/verify.
  - [ ] Monthly assessment create/update/approve/return.
  - [ ] Member create/update/retire/classification changes.
  - [ ] Aid release/payment status changes.
- [ ] Do not cache:
  - [ ] authenticated HTML pages
  - [ ] proof files or document downloads
  - [ ] per-user notifications
  - [ ] CSRF-bearing responses
- [ ] Confirm static caching deployment.
  - [ ] `collectstatic` runs in deployment.
  - [ ] WhiteNoise hashed assets keep long max-age.
  - [ ] `sw.js` keeps its no-cache behavior.
- [ ] Add tests.
  - [ ] Second heatmap call hits the cache.
  - [ ] Dues write invalidates the heatmap cache.
  - [ ] Assessment write invalidates the heatmap cache.
  - [ ] Cache keys differ by month/assessment/filter.
  - [ ] TTL `0` bypasses caching.
- [ ] Measure before/after query counts for the two heatmaps.

### Acceptance Criteria

- [ ] Repeated heatmap requests avoid duplicate aggregate queries within the TTL.
- [ ] A dues/assessment/member write invalidates the relevant cache.
- [ ] No authenticated HTML or proof media is cached.
- [ ] The app still works with LocMem in development and Redis in production.
- [ ] Cache staleness is bounded by the configured TTL even if an invalidation path is missed.

## Cross-Cutting Test Plan

- [ ] Run `python manage.py check`.
- [ ] Run `python manage.py makemigrations --check --dry-run`.
- [ ] Run targeted duplicate/upload tests.
- [ ] Run targeted dues notification tests.
- [ ] Run targeted unfiled-aid tests.
- [ ] Run targeted Superadmin role-manager tests.
- [ ] Run targeted caching tests.
- [ ] Run `pytest -q`.
- [ ] Manually verify:
  - [ ] exact duplicate dues proof
  - [ ] re-saved duplicate dues proof
  - [ ] claim proof duplicate
  - [ ] cross-page unpaid selection
  - [ ] bulk unfiled notify
  - [ ] Superadmin create/update/deactivate/reset
  - [ ] heatmap cache invalidation
  - [ ] document upload/replace/preview/download after upload-path changes

## Deployment and Rollout

- [ ] Back up the database and media before running the fingerprint migration/backfill.
- [ ] Run `python manage.py migrate`.
- [ ] Run `python manage.py backfill_upload_fingerprints --dry-run`.
- [ ] Review skipped/missing/colliding rows.
- [ ] Run `python manage.py backfill_upload_fingerprints`.
- [ ] Run `python manage.py collectstatic --noinput`.
- [ ] Bump changed JS cache-busting versions in templates.
- [ ] Deploy.
- [ ] Run smoke tests.
- [ ] Monitor `409` upload blocks for false positives.
- [ ] Monitor cache hit rate and stale-data reports.

## Risks and Mitigations

- [ ] Normalized matching may reject visually similar but distinct scans.
  - Mitigation: clear `409` wording, monitor blocked uploads, and allow a future override workflow.
- [ ] Raw document upload paths may use different `file_path` semantics.
  - Mitigation: test upload, replace, preview, and download; use `resolve_document_file()` compatibility.
- [ ] Backfill may be slow on large media directories.
  - Mitigation: `--dry-run`, `--limit`, and run off-peak.
- [ ] Fingerprints remain after file deletion and can block re-upload.
  - Mitigation: document the audit-retention behavior; add a cleanup command later if needed.
- [ ] Action-PIN gating may block a Superadmin without a PIN.
  - Mitigation: show a PIN setup prompt and preserve the existing PIN error codes.
- [ ] Cache invalidation may miss a write path.
  - Mitigation: 30-second TTL, central version bump helper, and tests for the main writes.
- [ ] Bulk notify may race with the single-item endpoint.
  - Mitigation: reuse the same unread-dedupe helper and skip duplicates.

## Out of Scope

- [ ] Full Role/Permission RBAC models.
- [ ] Rewriting every hardcoded `require_role(...)` guard.
- [ ] Changing the older department-detail reminder modal.
- [ ] Caching authenticated dashboard HTML.
- [ ] Changing the President officer manager UX beyond shared-helper extraction.
- [ ] Automatic cleanup of orphaned fingerprint rows.

## Definition of Done

- [ ] All phase checkboxes above are complete.
- [ ] Migration `0173` is applied.
- [ ] Fingerprint backfill has been run.
- [ ] `pytest -q` passes.
- [ ] `python manage.py check` passes.
- [ ] `python manage.py makemigrations --check --dry-run` reports no missing migrations.
- [ ] Duplicate dues/claim uploads are blocked with `409` and leave no partial rows.
- [ ] Unpaid dues selection works across pages and for the selected month.
- [ ] Bulk unfiled-aid notify works and dedupes.
- [ ] Superadmin can manage officer accounts/roles safely.
- [ ] Heatmap caching is active and invalidates on writes.
- [ ] Deployment notes for migration, backfill, and `collectstatic` are updated.
