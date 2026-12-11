# Feature specification · Keep the focused listing action visible

**Status** Draft for independent review

**Tracking** [Extension issue 12](https://github.com/Ejupi-Labs/kareero-browser-extension/issues/12)

A person using the Listing Preview toolbar by keyboard can see which delivery action has focus and what happened when an operation settles. In paired Firefox, Check kept computed focus after Send and Check, but status growth pushed the button and focus outline below the edge of a 600-pixel-high popup. An extra Page Down exposed the button. The correction belongs to the toolbar interaction. The installed desktop listing journey has its own acceptance in [Harness issue 41](https://github.com/Ejupi-Labs/kareero-harness/issues/41).

## User scenarios and testing

### US1 · Keep the next delivery action in view (P1)

A person reads one supported listing, chooses **Send to Kareero**, then presses **Check review status**. On a confirmed Send, the shown status explains the local receipt and the next action is visible. Check retains focus when it remains usable and shows the latest occupancy separately. At normal and constrained popup heights, both the complete control and its focus indicator fit before another key is pressed.

**Independent test.** Drive Return on Send and Space on Check in the actual paired Firefox toolbar. Measure after each settlement at the observed 600-pixel height and again at a smaller available height. Include ordinary and wrapped status, a long preview and top and already-scrolled positions. Compare focus identity, computed name and role, visible bounds and outcome. Verify Page Down still scrolls preview content.

### US2 · Recover from a delayed or changed outcome (P1)

A long or delayed reply can reveal Check or make Retry available after a verified check. When the original action disappears, an enabled action for the same attempt, a fresh Read when required, or an actionable result gives the person a meaningful place to continue. People can also move focus or scroll to read during a delay. A late reply cannot reclaim their chosen position or update a different popup or capture.

**Independent test.** Use deterministic pending, confirmed, occupied, uncertain and retryable states. Verify fallback, no duplicate activation, and no extra user key or scroll needed after an owned settlement. Verify current status attribution and no movement after deliberate navigation, close or supersession. Include a viewport shrink with the same control still focused. Test actual geometry wherever a supported harmless installed state can provide it. Record controlled states and stock observations separately.

### US3 · Return from Firefox permission normally (P1)

A person opens the browser permission prompt through **Allow local delivery** and can proceed using ordinary browser navigation after grant, denial, dismissal or popup closure. The popup helps only while it owns focus, and delivery still requires a trusted activation on an eligible current preview.

**Independent test.** In separate clean paired profiles, follow native keyboard entry and actual return for grant, denial and dismissal. Measure the popup-open state, focus owner, effective grant and the next reachable action. Include return with focus in browser chrome or page content and a closed popup. Where the browser offers no eligible observation, record the reached boundary and missing evidence explicitly.

## Requirements

- **FR-001** After Send, Check or Retry settles, preserve a focused action that remains available for the same attempt. If it disappears and still owns the transition, move to the enabled next action for that attempt. Use Check after Send when available, a permitted Retry or fresh Read as appropriate, or the named result or status with a usable next Tab path. Keep focus stable during work and suppress duplicate activation.
- **FR-002** After relevant status or viewport reflow, show the complete focused action, its visible indicator and the actionable outcome inside the actual popup viewport before further input, when the popup and action still own that transition. Use only the scroll adjustment needed. Preserve ordinary tab order and scrolling, avoid a second scrolling region for delivery, and keep longer details and the whole preview keyboard reachable. Keep content readable at the constrained size without truncating the action or outcome.
- **FR-003** Respect deliberate focus and reading-position changes during an outstanding reply. Any delayed focus or reveal must still belong to the same live popup, current render and active control. Respect newer renders, document changes, popup closure, browser focus changes and intentionally moved focus within the popup. Do not re-focus an already visible control to reveal it.
- **FR-004** Firefox owns the permission prompt and its dismissal. Request permission only from a trusted activation of **Allow local delivery**. If the granted prompt leaves the active popup focused on Allow and the action disappears, choose enabled Send for a valid current preview or Read otherwise. After denial or dismissal without a grant, leave delivery off, the current eligible preview readable where it remains open, and Read and the explicit permission route reachable. Leave browser or page focus where the browser or user placed it. Re-entry uses ordinary keyboard navigation, and closure or capture invalidation requires a fresh eligible Read before Send.
- **FR-005** Keep status programmatically available through the existing status semantics. Preserve operation correlation and separate confirmed receipt, uncertain reply and current inbox occupancy. Check remains non-submitting and refers to the same operation. Keep the existing retry gate. Focus, layout, scrolling, status rendering, Escape, reopening and re-entry produce zero permission requests or SUBMITs. Keep delivery permissions, trusted activation, stale-preview guards, Browser v1 and native and desktop behavior compatible.
- **FR-006** Preserve the paired Chromium Listing Preview delivery path and the preview-only behavior of ordinary Firefox and Safari. Scope presentation to Listing Preview, accounting for the shared stylesheet used by the full Chrome browser session surface. Preserve the separately packaged read-only Companion and existing manifest capabilities.

## Success criteria

| Criterion | Measurable result |
| --- | --- |
| **SC-001** | In paired stock Firefox at a 600-pixel actual popup height and at a smaller recorded actual height, the active action's complete bounds, visible outline and actionable outcome fit after Send and Check before any corrective input. Record their bounds, the settled role, name, actual focus, status and scroll position. Include wrapped status and an already-scrolled popup. |
| **SC-002** | Deterministic mounted cases distinguish retained focus, meaningful fallback, unchanged scroll when the action is already visible, and deliberate focus or scroll movement during delayed replies. The installed keyboard evidence confirms ordinary scrolling, Escape and a usable fallback without focus stealing. |
| **SC-003** | Native Firefox consent evidence records effective permission, popup state and actual focus for Allow, Deny, dismissal and return. A popup-owned Allow transition reaches eligible Send or Read. Browser-owned focus stays where it landed and the user has a keyboard route back. Any unobserved route remains open. |
| **SC-004** | Automated fixtures assert permission and broker call counts and zero unintended effects across view-only events, stale or closed capture and Check. Stock evidence distinguishes trusted action, visible outcome and matching local admission from any directly witnessed attempted message. Confirm that Check does not submit and that retry and receipt semantics stay intact. Status remains accessible. Credit spoken announcements only when observed. |
| **SC-005** | An exact candidate passes the existing source, delivery, package and applicable security checks. A paired Chromium toolbar check covers the same visible-action contract. Preview-only Firefox and Safari retain Read with delivery absent. Bind any Safari archive digest change and record applicable shared-style presentation coverage and remaining platform limitations. |

## Assumptions and boundaries

Use the repository's supported synthetic loopback listing and disposable ordinary-user profiles. Measure the actual toolbar, which can be shorter than the physical display. Use the existing compatible Harness and receiver. Desktop accessibility, live application delivery, new permission scopes and a native transport or v1 change are outside this feature. The measured earlier case shows ordinary receipt readback. A deterministic uncertain or retryable fixture does not establish an actual lost native reply.

[Implementation plan](plan.md) · [Verification guide](quickstart.md) · [Tasks](tasks.md) · [Review checklist](checklists/requirements.md)
