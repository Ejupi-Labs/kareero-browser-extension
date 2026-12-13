# Tasks · Review a listing before local delivery

[Specification](spec.md) · [Plan](plan.md) · [Verification guide](quickstart.md)

## Review and establish the baseline

- [ ] T001 Resolve the [requirements checklist](checklists/requirements.md) with independent quality, design and architecture reviewers. Approve the exact written package before implementation. Record the focused-action dependency and the maintainer responsible for each installed surface.
- [ ] T002 Pin the Extension baseline, package variants, browser, Harness and receiver. Use the [controlled reference](quickstart.md#controlled-reference) to capture opening and settled Read at both toolbar heights. Establish usable read-only evidence for geometry, actual focus, speech, permissions, attempted messages and admitted exchanges. Identify unavailable methods explicitly. SC-001, SC-002, SC-003, SC-004, SC-005, SC-006.

## Define regressions before changing the popup

- [ ] T003 [US1] Extend `tests/popup.test.mjs` and `tests/listing.test.mjs` for explicit Read, no opening extraction, error recovery, field names before Read, exact inert values afterward, long values, absent data, invalidation and same-title replacement. Include the visible identity and action order. FR-001, FR-002, FR-005, SC-001.
- [ ] T004 [US2] Extend `tests/firefox-transfer-permission.test.mjs` and `tests/popup.test.mjs` for grant, rejection, checking, denial, dismissal, permission loss, prompt ownership and re-entry. Remove permission after a grant and while Check is pending. Regrant and settle the delayed reply. Verify no revived Retry, automatic submission or implicit Check. Verify disclosure and distinct Read and Send. FR-003, FR-004, FR-006, SC-002.
- [ ] T005 [US3] Extend `tests/popup.test.mjs` and `tests/listing-delivery.test.mjs` for confirmed versus uncertain receipt, occupied slot, original Check, refusal, loss of reply, fresh grant, expiry and restart. Include [A, B and C](plan.md#three-simultaneous-observations), predecessor recovery and a superseded Check. Contrast first refusal, local withholding, refused Retry, admission without commit and commit without reply. Count actions separately. FR-006, FR-007, SC-004, SC-005.
- [ ] T006 [US1] [US2] [US3] Add mounted presentation cases in `tests/popup.test.mjs` for reference and constrained viewports, permission and status reflow, focused Retry, named fallback and next Tab, repeated feedback, later focus, selected text, independent scroll and disposal. Preserve existing focus assertions. FR-004, FR-005, SC-003.
  - [ ] Reproduce and correct two spoken outcomes from one Check with the [spoken receipt comparison](quickstart.md#spoken-receipt-comparison). FR-005, FR-006, FR-007.
  - [ ] Reproduce a silent Firefox Read and Check and a doubled Chromium Send. Test both Firefox packages, stationary Check, incoming Check, named fallback, Retry, loss of focus, previous send and returning by keyboard. Apply the [feedback decision](plan.md) only to presentation. Repeat the [installed announcement comparison](quickstart.md#installed-announcement-comparison) on the candidate.
- [ ] T007 [US1] Protect each [package boundary](plan.md#package-impact) in `tests/package.test.mjs` and `tests/safari/source.test.mjs`. Check restricted styles, preview-only behavior, manual copy guidance and permission parity. FR-008, SC-006.

## Implement the reviewed presentation

- [ ] T008 [US1] Apply the [interaction design](spec.md#interaction-and-visual-design) in `src/popup.html`, `src/popup.css`, `src/popup.mjs` and the compatible `safari/popup.html`. Introduce the role, source and read time beside the relevant action, accessible full observation and distinct failure actions. Separate pre-Read field names from post-Read values. Keep Read, one scrolling surface and the existing shared package boundaries. FR-001, FR-002, FR-005, FR-008, SC-001, SC-006.
- [ ] T009 [US2] Position consent and disclosure in `src/firefox-transfer-permission.mjs` and coordinate them with the delivery controls in `src/popup.mjs`. Preserve trusted request timing and permission feedback. Invalidate Retry eligibility and stale grant replies across permission loss and regrant. FR-003, FR-004, FR-006, SC-002, SC-003.
- [ ] T010 [US3] Present current and previous results in `src/popup.mjs` using the [state table](plan.md#state-and-authority). Keep B’s Check separate from A’s prior receipt and C’s current cue and replacement eligibility. Retain operation identity, fallback and reveal ownership, selection, scroll and single announcements under delayed events. Keep the existing broker, persistence and protocol. FR-004, FR-005, FR-006, FR-007, SC-003, SC-004, SC-005.

## Verify the combined candidate

- [ ] T011 Reconcile the final reviewed focused-action changes. Run [source and packaging checks](quickstart.md#source-and-packaging), compare contents and permissions, and reconcile any staged Safari digest in `.github/workflows/safari-preview-build.yml`. Verify applicable CI and security checks on the exact tree. FR-008, SC-006.
- [ ] T012 [US1] [US2] [US3] Compare installed before and after frames using the [visual and interaction checks](quickstart.md#visual-and-interaction-checks). Include actual prompt outcomes, both painted heights including outer browser clipping, both themes, enlarged text, keyboard, pointer, speech, focus containment and the other affected packages. SC-001, SC-002, SC-003, SC-006.
- [ ] T013 [US2] [US3] Independently bind each [delivery case](quickstart.md#independent-delivery-evidence) to the installed pair. Separate actual attempts from admission, receipt and restart. Verify same-operation lost-reply recovery separately from [eligible original Retry](quickstart.md#eligible-original-retry). At each height prove incumbent contention, controlled Link, STATUS and GRANT, then grade grant conversion, commit, receipt with item and toolbar independently. SC-004, SC-005.
- [ ] T014 Obtain independent design, architecture and quality review of the exact assembly and sanitized evidence. Resolve findings and repeat affected checks after changes. Record each criterion’s disposition, remaining platform limits and cleanup in the review. Link the reviewed package, candidate, CI and observations to the tracking issue.

T001 precedes source work. Complete T002 before baseline comparison and T003–T007 before T008. Keep the shared renderer changes in order through T010. T011 precedes installed verification. Combine T012 and T013 observations only when they belong to the same tested case and build. T014 follows both.
