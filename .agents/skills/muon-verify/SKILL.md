---
name: muon-verify
description: Use before claiming any task in the muon workspace is done. Runs muon verify for the affected repositories and checks the definition of done.
---

# Verify

1. Run `muon verify <repo…>` for every repository you changed and read the full output. In a plain clone
   without the tool, run the `verify` command from the repository's `.muon/repo.yml`.
2. A missing checkout or `verify` command is incomplete verification (nonzero exit), not a pass.
   Report the gap. Each repository owns and evolves its command for its domain and stage; assess
   what it currently covers and report checks not run (developer guide §3). Do not create a dummy
   passing command or assume one command provides permanent or complete verification.
3. Check the definition of done:
   - tests that cover the change name the requirement IDs (CTest labels, test names);
   - `SPEC.md` or the docs describe the behaviour;
   - contract changes are in `core/contracts/` (or `contracts/` after extraction), not copied;
   - `muon agents sync --check` passes if rules, skills or repos files changed;
   - `muon legacy status` shows every legacy reference as LOCKED;
   - `muon status` shows no unexpected dirty repository or branch.
4. Report faithfully: what passed, what was skipped, and which hardware validation was not performed.

## Tiered Build & Sanitizer Discipline (Teamwork / Lanes)

Avoid redundant full rebuilds and sanitizer runs while preserving full verification coverage:

- **T1 — Worker inner loop:** Reuse persistent `build/dev` with `ccache` (enabled by `MuonCompileOptions.cmake`) and run targeted tests (`ctest --preset dev -R <id>`). Do not wipe build directories unnecessarily.
- **T2 — Worker handoff / lane merge:** Run `muon verify <changed-repos>` (incremental `dev` preset + parallel `ctest`). Include downstream repos only when contracts or public APIs changed. Do **not** create `build/asan` or `build/tsan` inside temporary worker worktrees.
- **T3 — Milestone / final audit gates (and concurrency/memory-ownership/WAL changes):** Run `cmake --preset asan && cmake --build --preset asan -j && ctest --preset asan` and `cmake --preset tsan && cmake --build --preset tsan -j && ctest --preset tsan` using persistent `build/asan` and `build/tsan` directories in the integrator lane only.
