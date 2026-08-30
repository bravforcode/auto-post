# docs/research/ — archive policy

This directory holds **frozen research artifacts** referenced by specs in `docs/superpowers/specs/`.

**Do not** read files in this directory into agent context by default — they are reference-only.

## archive/

One-time research outputs (e.g., external URL fetches, competitive analysis) that backed a spec. Once the spec is approved, move here to avoid context bloat. Each file should be referenced by the spec that uses it.

**Naming:** `YYYY-MM-DD-<topic>.md`

## Quarantine policy

If a research file becomes **action-relevant** again (e.g., spec changes, new evidence), copy it back to `docs/research/` (root) with a new date prefix and a `delta-from-archive.md` companion explaining the new findings.

**Do not** edit files in `archive/` directly — they are historical record.
