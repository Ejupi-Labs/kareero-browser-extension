# Implementation plan · Keep the focused listing action visible

**Status** Draft for independent review

**Specification** [User scenarios and requirements](spec.md)

## Summary

Keep the current delivery state machine and native boundary. Correct the shared Listing Preview presentation when a settled action causes reflow in a browser-capped popup. Firefox permission settlement stays a separate focus boundary. Use the least document scroll needed, keep a meaningful fallback when a focused action disappears, and preserve focus and scroll chosen while the operation was pending.

## Technical context

Use the existing JavaScript modules, HTML and CSS. The [popup renderer](../../src/popup.mjs) renders status above normal-flow delivery controls in the [Listing Preview markup](../../src/popup.html). The [stylesheet](../../src/popup.css) draws an outline beyond the button border. The current renderer re-focuses only when a delivery control or its section leaves the DOM's usable path. Keeping logical Check focus alone does not ensure that its current bounds fit the capped toolbar.

Use the popup document as the scroll owner. Keep the action and key outcome together and all content reachable. When the popup still owns settlement, require full containment of the focused action or named fallback, its visible indicator and the actionable outcome in the actual viewport before corrective input. Preserve the named fallback's usable next Tab target. Avoid fixed screen coordinates and repeated focus or scroll work during unrelated updates. When bounds already fit, leave the scroll position alone. Keep longer detail reachable by ordinary scrolling. Any deferred work must be invalidated at newer render, intentional user navigation or reading-position change, document replacement, popup disposal or loss of relevant focus.

Defer focus and reveal independently of operation settlement. In the [existing popup tests](../../tests/popup.test.mjs), late Send can legitimately report **Previous send** against its original capture. A refusal belonging to the recorded predecessor can restore Check for its exact operation and fence a superseded Check. Preserve those results alongside the newer capture, with no deferred focus or scroll from the older action. An unrelated or timed-out ordinary Check cannot replace newer occupancy or restore retry authority. A disposed popup has no continuation. In the ownership checks, a deliberate in-popup focus move and a deliberate scroll while the same action retains focus are distinct cases.

The [Firefox consent module](../../src/firefox-transfer-permission.mjs) requests the existing permissions under trusted initiation. Reuse its popup-owned handoff to eligible Send or Read and respect browser-owned focus. Treat denial, dismissal and a browser-driven close or move as separate observed outcomes. Show the effective off state through visible and programmatic status, including at the first usable view on re-entry, while retaining the existing trusted permission route. The popup view must not call [delivery transport](../../src/listing-delivery-client.mjs) or permissions merely to reveal a control or announce its result. The [broker](../../src/listing-delivery-background.mjs) keeps the existing binding, trusted intent and retry checks. The native host and v1 protocol remain compatible. No schema, persistence or dependency changes are needed.

## Compatibility and authority check

| Surface | Relationship and required verification |
| --- | --- |
| Paired Firefox and Chromium Listing Preview | Share popup HTML, JS and CSS. Qualify actual paired toolbar geometry on both. Firefox-only consent still uses the browser prompt. |
| Ordinary Firefox | Shares the Listing Preview source. Build and verify Read and absence of delivery and native permission affordances on the ordinary XPI. |
| Safari preview | Uses [its own popup HTML](../../safari/popup.html) and shares staged JS and CSS. Run [staged source](../../tests/safari/source.test.mjs) and [bundle shape](../../tests/safari/bundle_shape.py) checks, and verify actual layout if the shared changes reach it. A changed staged resource changes the deterministic archive. Compare it with the [workflow digest](../../.github/workflows/safari-preview-build.yml) and update the pin in the reviewed candidate if needed. |
| Full Chrome browser session | Uses a [different popup](../../src/browser-session.html) with the shared stylesheet. Keep any style change scoped to Listing Preview. Verify its presentation and package where a shared stylesheet changes. |
| Read-only Chrome Companion | [Separate packaged source](../../companion/package.py), including its own stylesheet. Run existing checks and preserve its capabilities and package boundary. |

Follow the [repository instructions](../../AGENTS.md). Review the written package before implementation. Keep the production change within the approved popup and shared-package impact. Prefer the existing unit and package tools and synthetic fixtures. A browser screenshot is geometry evidence. Computed focus, browser prompt ownership, operation counts and status semantics require their own observations. Bind code review, package results and installed evidence to the exact candidate. Store only sanitized evidence with the candidate.

## Project structure

```text
specs/keep-focused-listing-action-visible/
├── spec.md
├── plan.md
├── quickstart.md
├── tasks.md
└── checklists/requirements.md

src/
├── popup.html
├── popup.css
├── popup.mjs
└── firefox-transfer-permission.mjs

tests/
├── popup.test.mjs
├── firefox-transfer-permission.test.mjs
├── listing-delivery.test.mjs
├── package.test.mjs
└── safari/
```

Start with deterministic view and authority regressions. Use mounted cases to make delayed replies, focus movement and scroll without a focus move repeatable. Then verify the real toolbar using the [scenario matrix and independent admission readback](quickstart.md). At both heights, pass only when the entire focused action, including Retry, or named fallback, its indicator and actionable outcome fit without clipping before corrective input. Verify the named fallback's next Tab target. Missing installed geometry remains incomplete. Independent readback must tie the operation and both exchanges to the verified Firefox principal `firefox-addon:listing-inbox@kareero.org` at the pinned Harness revision. Verify the entire set changes from one SUBMIT to the same SUBMIT plus one same-operation STATUS, with zero second SUBMIT or GRANT and the original custody intact. Missing admission evidence stays incomplete and distinct from unobserved launch or attempted messages. Check independent review, package and applicable security gates in the [ordered tasks](tasks.md).

## Recognize completed keyboard travel without recapturing a reader

A Firefox document measuring 352 by 389 CSS pixels retained the employer during a pending Check. After Shift+Tab and Tab, focus returned to Check with a collapsed selection. The lower edge of the focus outline remained about 18 pixels below the viewport. A zero-delay observer ran before the new focus arrived. That sequence alone does not establish when the product's timer expired.

Keep the existing rules for delivery, consent, future settlement and focus replacement. First demonstrate the clipped arrival with an event turn between Tab and the focus change. Where native Firefox completes the local move before the corresponding trusted key release, allow a single, narrowly scoped visibility adjustment. Require evidence of the original uncanceled local Tab, actual travel and the matching focused destination in the same live popup. A new task or focus event alone is insufficient. Do not retain any new right to reveal a later result. Use the existing document scroller, effective toolbar bounds, measured outline and result fit. Avoid a new scroll region, forced focus, synthesized input, fixed correction distances and duplicate announcements.

## Recover an unconfirmed retry in the listing preview

Extend the existing popup and delivery tests with isolated synthetic operations. Exercise the real popup controller and broker together wherever the test fixtures permit. Use deterministic delivery responses and fresh in-memory storage for each history. Keep submitted requests, status requests, durable records, volatile retry choices and rendered labels separately observable. Preserve the existing transport format, ordinary Firefox and Safari preview limits, and Chromium behavior.

Compare three independent histories. In the first, only the broker is replaced. Keep the same live popup, page, captured listing and storage. The new broker has no in-memory retry choice and makes no dispatch for the obsolete request. A second commits but loses its reply. A third has no confirmed receipt and a different inbox occupant. For a previous receipt in the same storage history, first confirm the earlier send and check that its inbox slot has cleared before storing the next operation. If the earlier send is in a separate profile, follow it only in the desktop record. The current popup cannot infer that receipt. For each history check the current listing once, preserve the outcome on a passive read and then exercise obsolete or mismatched callbacks on separate fixtures. Use [the desktop recovery specification](https://github.com/Ejupi-Labs/kareero-harness/tree/main/specs/firefox-listing-recovery) for native evidence. Mock dispatch does not establish a native write or an installed Firefox result.

Limit this change to verification. A change to runtime behavior requires a reproduced defect and a separately reviewed correction.
