---
trigger: always_on
description: Mandatory workspace rollback workflow triggered whenever the user types "rollback" or asks to restore the saved checkpoint.
---

# Permanent Rollback Checkpoint Rule

- **Trigger:** Whenever the user types `rollback` (or asks to roll back to the saved checkpoint).
- **Exact Target:**
  - Git tag: `rollback-checkpoint`
  - Backup branch: `backup/rollback-checkpoint`
  - Exact Commit SHA: `6179ac00bc424bd1b4bb119c30568229258ed754`

## Mandatory Rollback Procedure

1. **Create a safety snapshot first** so nothing is silently lost:
   - Create a timestamped safety branch at current `HEAD`:
     `git branch safety/pre-rollback-<yyyyMMdd-HHmmss> HEAD`
   - If there are uncommitted edits (tracked or non-ignored untracked), stash them while **excluding `.env*` and `.venv`**:
     `git stash push -u -m "pre-rollback-<yyyyMMdd-HHmmss>" -- . ":!.env*" ":!.venv"`
2. **Restore cleanly to the locked checkpoint** without touching secrets or local virtualenv:
   - NEVER delete or commit `.env`, `.env.local`, or any secret/credential files.
   - NEVER run `git clean -fdx` (would wipe `.env.local` and `.venv/`).
   - Run: `git reset --hard rollback-checkpoint`
   - Note: `safety/pre-rollback-<yyyyMMdd-HHmmss>` preserves all commits and files from after `6179ac00bc424bd1b4bb119c30568229258ed754` (including `.agent/rules/rollback-checkpoint.md` and `scripts/rollback.ps1` if you need to re-reference them locally).
3. **Verify restoration:**
   - Run `git log -1` and `git status`
   - Run `.\.venv\Scripts\python.exe -B -m py_compile main.py` (or `python -B -m py_compile main.py`)
4. **Confirm before touching remotes:**
   - Before pushing the rolled-back state to GitHub/Vercel, report the restored commit and explicitly ask the user whether they also want to update remote production (`git push --force-with-lease` or a clean `git revert` commit).

## Lock Rule

- **NEVER** move, delete, force-update, or overwrite the `rollback-checkpoint` tag (or `backup/rollback-checkpoint` branch) unless the user explicitly says `"update rollback checkpoint"`.
