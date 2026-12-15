# Specification · Guide a local Firefox preview

**Status**: Draft · **Created**: 2026-12-15

## User scenarios and testing

### P1 · Preview without a desktop
A contributor packages the ordinary preview, loads it in a disposable Firefox profile and reads a repository-local synthetic page offline. The result shows **Research Associate, Materials**, **Linden Field Lab**, the expected excerpt and source identity. A broken required title or unsupported page produces a safe next action without sending. Independently test from a clean checkout with no paired desktop.

### P2 · Opt in to delivery
A contributor can separately choose the paired package and registration, explicitly permit and send the reviewed preview, and understand passive Check, uncertainty and permitted Retry. Denial or unavailable desktop leaves preview usable. The receiving desktop and cold comparison are verified in the coordinated cross-product trial.

### P3 · Contribute safely
A contributor finds tests, specifications, review and reporting instructions. Public forms solicit safe synthetic reproduction and known limits. A private reporting channel is described as available only after administrator verification without sending a report.

## Requirements

- **FR-001**: Guide a clean checkout, prerequisites, source tests, fresh output, artifact names and hashes, temporary loading in a disposable Firefox profile and unsigned development versus supported installation. Record exact revision, Firefox, platform and architecture.
- **FR-002**: Supply a repository-local, offline controlled fixture and launch instructions for the reader's exact `http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1` URL. Match `src/listing.mjs`: exactly one Odoo generator and canonical URL, one JobPosting under the recruitment wrapper, visible heading and matching title metadata, organization metadata, description between heading section and trailing structure. Fix the title and employer above and use the synthetic description and expected normalized excerpt **Study sample materials. Record observations in a shared notebook. This is a fictional local listing.** Bind only loopback; no external resources, employer contact or additional browser permissions.
- **FR-003**: Provide a deterministic negative control at the same supported URL with missing or mismatched required title evidence, plus an unsupported page case. Explain expected safe failure and fresh Read; no stale preview or Send. Isolate fixture variants and stop only the owned server.
- **FR-004**: Explain the separate paired XPI, matching desktop and per-user registration, explicit permission, exact shared listing fields, Send, passive Check, original-operation uncertainty and Retry only after explicit safe confirmation. Denial and unavailable host retain preview and recovery; remove only test pairing and preserve saved work. No protocol or permission expansion.
- **FR-005**: Explain relevant tests and package comparisons, behavior specification and review, coordination of desktop changes, public templates with platform, revision, reproduction, expected/actual, checks and limits, and safe reporting. Preserve artwork and release requirements; qualify unsupported or untested environments and private channel availability.

## Success criteria

- **SC-001**: An independent contributor follows candidate instructions from a clean checkout with disconnected desktop and fresh profile, records artifact identity and platform, and reads all expected fields using keyboard. The fixture works without external service, account or paid model.
- **SC-002**: Missing required title evidence and an unsupported page each yield a safe recovery with no Send; existing permissions are unchanged. The fixture binds loopback and needs no extra extension permissions.
- **SC-003**: Separate opt-in paired instructions explain consent, shared data, passive status, uncertainty, Retry, denial, unavailable registration and safe removal. The paired receipt and cold desktop comparison are separately evidenced.
- **SC-004**: Source and package checks, local links and template fields pass; a verified private channel is reachable without a report or remains a publication hold. Package and platform limitations are explicit.

[Plan](plan.md) · [Verification](quickstart.md) · [Tasks](tasks.md) · [Checklist](checklists/requirements.md)
