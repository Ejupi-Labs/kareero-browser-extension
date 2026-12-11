# Implementation plan · Keep the focused listing action visible

**Status** Draft for independent review

**Specification** [User scenarios and requirements](spec.md)

## Summary

Keep the current delivery state machine and native boundary. Correct the shared Listing Preview presentation when a settled action causes reflow in a browser-capped popup. Firefox permission settlement stays a separate focus boundary. Use the least document scroll needed, keep a meaningful fallback when a focused action disappears, and preserve focus and scroll chosen while the operation was pending.

## Technical context

Use the existing JavaScript modules, HTML and CSS. The [popup renderer](../../src/popup.mjs) renders status above normal-flow delivery controls in the [Listing Preview markup](../../src/popup.html). The [stylesheet](../../src/popup.css) draws an outline beyond the button border. The current renderer re-focuses only when a delivery control or its section leaves the DOM's usable path. Keeping logical Check focus alone does not ensure that its current bounds fit the capped toolbar.

Use the popup document as the scroll owner. Keep the action and key outcome together and all content reachable. After the relevant layout settles, consider the rendered action and outline relative to the actual scrollport. Avoid fixed screen coordinates and repeated focus or scroll work during unrelated updates. When bounds already fit, leave the scroll position alone. When the viewport is too short for long detail, keep the actionable outcome with the control and leave the remaining content reachable by ordinary scrolling. Any deferred work must be invalidated at newer render, intentional user navigation or reading-position change, document replacement, popup disposal or loss of relevant focus.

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

Start with deterministic view and authority regressions. Use mounted cases to make delayed replies, focus movement and scroll without a focus move repeatable. Then verify the real toolbar using the [scenario matrix and independent admission readback](quickstart.md). Measure Send, Check, Retry and named-result fallback in both actual toolbar heights. Confirm the full control and outline or focused result, actionable status and the fallback's next Tab target. A mounted fixture can exercise state without establishing installed geometry. Independent store readback must join the candidate's actual installed add-on and selected receiver to the scoped SUBMIT, custody and STATUS records. Keep any missing admission witness incomplete and distinct from unobserved transport details. Check independent review, package and applicable security gates in the [ordered tasks](tasks.md).
