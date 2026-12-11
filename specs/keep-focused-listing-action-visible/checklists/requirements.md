# Requirements review checklist · Focused listing action visibility

Independent review of the written package precedes implementation. Check the quality and coverage of the requirements here. Record executed candidate outcomes using the [verification guide](../quickstart.md).

- [ ] CHK001 Do the [scenarios](../spec.md#user-scenarios-and-testing) distinguish computed focus, visible focus indicator, current viewport, status and control reachability?
- [ ] CHK002 Do FR-001 through FR-003 define who owns the transition, what happens when the focused action remains or disappears and how delayed feedback respects newer focus, scroll, documents and popup lifetime?
- [ ] CHK003 Do SC-001 and SC-002 require actual viewport and focus-indicator geometry before corrective input across both heights, wrapped status, long preview and top and already-scrolled positions?
- [ ] CHK004 Do FR-004 and SC-003 separate browser-owned and popup-owned focus for grant, denial, dismissal, closure and keyboard return, with an explicit missing-evidence outcome?
- [ ] CHK005 Do FR-005 and SC-004 preserve the trusted permission and submission actions, current capture, retry gate, non-submitting Check, existing v1 and separate receipt, uncertainty and occupancy states?
- [ ] CHK006 Does the evidence distinguish deterministic fixtures, actual installed behavior, spoken feedback, trusted actions, admissions and observed transport counts?
- [ ] CHK007 Do FR-006, SC-005 and the [compatibility plan](../plan.md#compatibility-and-authority-check) name paired Chromium, ordinary Firefox, Safari and the two Chrome companion surfaces at their existing capabilities, including shared resource and archive-digest checks?
- [ ] CHK008 Are the [tasks](../tasks.md) ordered with written review, deterministic regressions, scoped changes, candidate checks and independent installed review, with incomplete evidence carried forward explicitly?
