# Tasks · Keep the focused listing action visible

[Specification](spec.md) · [Plan](plan.md) · [Verification guide](quickstart.md)

## Phase 1 · Review and prepare

- [ ] T001 Obtain independent review of the exact written package. Resolve requirements, architecture and test findings before starting source work.
- [ ] T002 Record the reviewed Extension baseline, compatible Harness inputs and affected package matrix. Confirm the pre-existing source tests and the independent installed methods for actual focus, geometry and native prompt observations. Carry any missing method as an explicit evidence dependency. Covers SC-001, SC-003 and SC-005.

## Phase 2 · Deterministic regressions and scoped implementation

- [ ] T003 [US1] Extend `tests/popup.test.mjs` for retained Check, Send yielding to Check, relevant status reflow, resize with the action still focused and current scroll ownership. Cover wrapped status, already-visible and already-scrolled positions. Maps to FR-001 and FR-002 and supports SC-001 and SC-002.
- [ ] T004 [US2] Extend `tests/popup.test.mjs` and existing delivery tests for fallback, pending-state activation guards, original operation correlation, current-generation checks and deliberate focus or scroll movement before a delayed response. Cover receipt, uncertainty, occupancy, retry and stale capture. Assert zero extra SUBMITs or permission requests and a non-submitting Check. Maps to FR-001, FR-003 and FR-005 and SC-002 and SC-004.
- [ ] T005 [US3] Extend `tests/firefox-transfer-permission.test.mjs` for trusted explicit request, grant with owned focus, denial, dismissal, moved focus, current versus invalidated preview and closure. Map normal browser re-entry to installed verification. Covers FR-004 and supports SC-003 and SC-004.
- [ ] T006 [US1] Implement the minimal Listing Preview presentation change in `src/popup.mjs` and, where needed, its markup or scoped CSS. Retain the active usable action, meaningful fallback and visible outcome. Preserve document scrolling and the complete focused action and outline. Covers FR-001 and FR-002.
- [ ] T007 [US2] Apply live popup and render ownership to delayed visibility updates. Maintain same-operation status, the existing busy and retry rules and stale-preview handling. Covers FR-003 and FR-005.
- [ ] T008 [US3] Preserve or correct the Firefox consent focus handoff only where the popup still owns it. Preserve permissions and transport boundaries. Covers FR-004 and FR-005.

## Phase 3 · Candidate verification and independent review

- [ ] T009 Run the existing source, delivery, package and applicable security checks. Verify preview-only behavior and shared stylesheet scope. Check and reconcile the Safari resource digest for changed staged resources. Covers FR-006 and SC-005.
- [ ] T010 Under the installed verification assignment, bind paired Firefox evidence to the exact candidate. Measure settled Send, Check, fallback and longer status at the recorded and smaller actual heights. Record native consent and re-entry as separate cases. Verify the bounds of the focused control, the whole focus indicator and the actionable outcome, plus ordinary scroll, authority and cleanup using the verification guide. Covers SC-001 through SC-004.
- [ ] T011 Bind paired Chromium and other applicable installed shared-surface checks to the candidate. Verify discrete Read and delivery affordances for each package. Record any missing platform prerequisite. Covers SC-005.
- [ ] T012 Give independent QA and the required reviewers the exact assembly, package and evidence identities, check results, criterion verdicts, setup limits and cleanup. Resolve revision-bound findings before advancing.

Follow the phase order. T003 through T005 define the boundaries before production changes. The packaging and scope checks in T009 precede the installed candidate exercise. Rebind affected evidence if the candidate changes.
