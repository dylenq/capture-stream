---
status: testing
phase: 01-test-and-ci-foundations
source: [01-VERIFICATION.md]
started: 2026-11-29T11:59:49Z
updated: 2026-11-29T11:59:49Z
---

## Current Test

number: 1
name: CI is green on GitHub
expected: |
  After the branch is pushed and a pull request is opened, the CI workflow runs.
  The server job passes on Python 3.11 and 3.13 (compile check, 37 unit tests, demo smoke test)
  and the client job passes on macos-15 (release build, 28 tests). The ThreadSanitizer step
  may report a failure without failing the job until Phase 3.
awaiting: user response

## Tests

### 1. CI is green on GitHub
expected: After pushing reliability-wifi-tests and opening a pull request, both the server matrix (Python 3.11 and 3.13 on ubuntu-24.04) and the client job (macos-15) finish green. If the client job fails to build on the default Xcode 16.4, uncomment the xcode-select line in .github/workflows/ci.yml.
result: [pending]

## Summary

total: 1
passed: 0
issues: 0
pending: 1
skipped: 0
blocked: 0

## Gaps
