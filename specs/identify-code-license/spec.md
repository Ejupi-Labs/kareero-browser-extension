# Identify the browser code license

**Status:** Draft · **Tracking:** [Browser code terms](https://github.com/Ejupi-Labs/kareero-browser-extension/issues/17) · [Distribution review](https://github.com/Ejupi-Labs/kareero-harness/issues/82)

## User scenarios and testing

### Find the terms (P1)

A contributor opens an independent clean checkout and finds the project code license at the root, with the complete authoritative text and a clear version-only declaration covering first-party preview, delivery and Companion source. **Independent test:** compare the root license byte-for-byte with the official GNU text; follow the README link and inspect its stated scope.

1. Given the candidate checkout, when the contributor reads the root statement, then first-party project code is identified as AGPL-3.0-only and the license text is reachable.
2. Given the GNU text includes its own application example, when compared to the official text, then the example remains unchanged and is not mistaken for the project's actual choice.

### Understand boundaries (P1)

A distributor can distinguish code from artwork and third-party material, and see what still needs artifact-specific review. **Independent test:** trace each extension and Companion runtime icon, copied asset and package input to its source and notices, and record unresolved obligations by component without claiming distribution approval.

## Requirements

- **FR-001:** Place the unmodified official GNU Affero General Public License version 3 text at the root and state the explicit `AGPL-3.0-only` choice for first-party code in a discoverable root location. Cover preview, delivery and Companion source. Do not infer a rightsholder or change the GNU example.
- **FR-002:** Keep browser manifests valid, package contents and permission sets stable; do not invent a WebExtension license field. Preserve existing package, transport, registration and user-data behavior.
- **FR-003:** Explain the actual scope of extension and Companion artwork notices and third-party terms. Account for runtime icons, copied assets and package sources. Preserve attribution and separate rights; do not broaden brand rights or relicense third-party material. Identify missing artifact-specific decisions.
- **FR-004:** Verify from an independent clean source tree the exact license bytes, local links, source and packaging checks, archived inventory, manifests and artwork against their inputs, and unchanged unrelated notices. Bind evidence to the exact candidate; joint artifact and distribution decisions remain with the [parent review](https://github.com/Ejupi-Labs/kareero-harness/issues/82). The source change adds no user action, runtime permission or release approval. Contribution setup, service licensing, publication and artistic-rights changes are outside scope.

## Success criteria

- **SC-001:** The candidate's root text matches all 34,523 bytes of the official text and SHA-256 `0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0`; first-party scope and version-only declaration are discoverable from the root.
- **SC-002:** All applicable preview, delivery and Companion packages retain valid manifests, the same permission sets and expected payload contents compared with the base, with no unsupported license manifest field.
- **SC-003:** Each examined icon, copied asset and third-party input has an origin, applicable notice and disposition or a named unresolved gap; source-tree inventory is not represented as a completed artifact inventory.
- **SC-004:** Independent review records candidate identity, command outcomes and pass/fail/incomplete for each criterion. Missing platform or artifact evidence remains incomplete and blocks the corresponding distribution claim.

## Carry the code license with each browser package

A contributor with an archive and an exported source tree must be able to read the code license and verify which files built that web payload. The earlier source-only adoption left package contents unchanged. This separate packaging change covers Chromium, Firefox preview, paired Firefox, Browser Session, Companion and Safari web resources.

- **Documents.** Carry two additional regular inert files at the root of each payload. LICENSE contains the complete root text in repository LF form. SOURCE.json names the code scope, separate artwork notice and exact inputs. The Safari stage and archive carry the same bytes. Entries are useful offline, with no executable behavior.
- **Traceability.** A reviewer can independently match every other member and the inputs that produced it. Identify any generated or normalized member, including public identity evidence, without local paths, private build context or a guessed revision. The same source bytes and options must give the same document. Changed bytes must change the corresponding evidence.
- **Compatibility.** Keep all earlier runtime members, their actual bytes for a given checkout, manifests, permissions, identities, icons, notices, public packaging options and refusal to overwrite. No extra prerequisite for a normal package. Retain the explicit archive identity checks. Test builders without Git metadata.
- **Boundary.** Record the candidate revision and archive digests together after independent verification. A source receipt identifies files to check. It conveys no rights over the mark, certifies no publisher, and by itself makes no claim that corresponding source is available publicly. Apple signing and distribution of native applications require separate evidence.
