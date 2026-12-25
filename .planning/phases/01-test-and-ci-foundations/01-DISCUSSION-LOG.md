# Phase 1: Test and CI foundations - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-11-29
**Phase:** 1-Test and CI foundations
**Areas discussed:** Swift test target, Pure extractions, Golden header fixtures, Characterising current behaviour, CI shape

Run in `--auto` mode: every choice below was made by Claude taking the recommended option. No questions were put to the owner.

---

## Swift test target

| Option | Description | Selected |
|--------|-------------|----------|
| Test the executable target | `@testable import CaptureStream` from a new test target; no source moves | ✓ |
| Split out a library | `CaptureStreamCore` library holding the pure code; app types become `public` | |

**User's choice:** [auto] Test the executable target (recommended default)
**Notes:** Stack research ran this locally and it worked. The library split is kept as a fallback if the CI toolchain disagrees.

---

## Pure extractions

| Option | Description | Selected |
|--------|-------------|----------|
| Extract splitter and assembler now, no behaviour change | Tests exist before the fixes; later phases change behaviour under test | ✓ |
| Extract during the fix phases | Fewer commits, but fixes land without a before-and-after test | |

**User's choice:** [auto] Extract now (recommended default)

---

## Golden header fixtures

| Option | Description | Selected |
|--------|-------------|----------|
| Committed binary fixtures checked by all three implementations | Server, `probe.py` and the Swift parser each tested against the same bytes | ✓ |
| Python test writes fixtures that the Swift test then reads | Order-dependent; a wrong server layout would silently regenerate the fixture | |
| Hard-coded byte arrays duplicated in each test suite | Two more copies of the layout to drift | |

**User's choice:** [auto] Committed binary fixtures (recommended default)
**Notes:** This replaces the approved plan's "Python test writes the fixtures" with fixtures that are committed, because a generated fixture cannot catch a wrong server layout.

---

## Characterising current behaviour

| Option | Description | Selected |
|--------|-------------|----------|
| Assert today's behaviour, annotate known bugs with the requirement that fixes them | Phase 2 flips the assertion with the fix | ✓ |
| Write the tests for the fixed behaviour and mark them expected-failure | Leaves expected failures in a green suite | |

**User's choice:** [auto] Assert today's behaviour (recommended default)

---

## CI shape

| Option | Description | Selected |
|--------|-------------|----------|
| One workflow, two jobs, pinned runners, ThreadSanitizer non-blocking for now | `ubuntu-24.04` and `macos-15`; TSan becomes blocking in Phase 3 | ✓ |
| ThreadSanitizer blocking from the start | CI would be red until Phase 3 lands | |
| Floating `-latest` runners | Toolchain changes under the project without a commit | |

**User's choice:** [auto] One workflow, two jobs, pinned runners (recommended default)
**Notes:** The approved plan named `macos-14`; research found that image was retired on 2026-11-02, so `macos-15` is used.

---

## Claude's Discretion

- Test file names and grouping
- Wording of the fixtures README
- How the smoke script waits for the server port

## Deferred Ideas

- Packet-loss option on the demo source (v2, WIFI-08)
- Blocking ThreadSanitizer step (Phase 3)
- Control-protocol loopback tests (Phase 2, TEST-02)
- Lint and format tooling
