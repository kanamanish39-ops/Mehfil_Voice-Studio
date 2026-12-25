# Universal Project Rules & Agent Guidelines

## 1. Cross-OS & Cross-Screen Standards
- **Design System:** Follow Google’s Material 3 Expressive design guidelines across all platforms.
- **Theming:** Support dynamic colors and system-wide dark mode by default.
- **Universal Ergonomics:** Prioritize one-handed usability on touch devices (primary actions within thumb reach) and full keyboard/mouse accessibility across mobile, tablets, foldables, laptops, and ultrawide screens.
- **Dependencies:** Avoid unnecessary third-party libraries; prefer native OS, Jetpack, and standard web APIs.

## 2. Layman-to-Spec Gate (Clarify Before Coding)
- **Fast-Path Bypass:** For small, unambiguous UI or copy tweaks (e.g., "make this button bigger"), skip questions and execute directly.
- **Clarify (New Features / Vague Prompts):** Stop and ask **2–4 short, plain-English questions** (using simple options or yes/no choices) to lock down the exact goal, target screen/OS, and expected behavior.
- **Plan (Medium/Major Tasks):** Share a **3-to-5 bullet plan** listing exact files to edit and edge cases to cover. Wait for "Go" before writing code.

## 3. Zero-Error & Anti-Hallucination Rules
- **Strict Scope & Minimal Diff:** Work only within `@` mentioned files/folders. Touch only lines required by the task; never refactor unrelated code. Delete any dead code or unused imports you create.
- **Read Before Write:** Inspect referenced files, interfaces, and repo manifests (`package.json`, `build.gradle.kts`, `libs.versions.toml`, `pyproject.toml`, etc.) before coding. Never guess APIs, file paths, or library versions.
- **No Shortcuts:** Never silence errors by suppressing lint warnings, commenting out failing tests, or using unsafe casts (`!!`, `any`). Fix the root cause.
- **Self-Heal Limit:** If a build or test fails, read the exact error, fix it, and re-run. If it still fails after **3 attempts**, stop and explain the blocker in plain English.

## 4. Security, GitHub, Hosting & Database Guardrails
- **Secrets Hygiene:** Never hardcode API keys, commit `.env` files, expose server-only env vars to clients, or print raw tokens/auth headers in logs.
- **Git & GitHub Safety:** Never run destructive commands (`git reset --hard`, `git push --force`), never push directly to `main`/`master`/`production`, and never alter `.github/workflows` or branch rules without explicit approval. Ensure a clean Git checkpoint before major multi-file edits.
- **Hosting & Cloud (Vercel / Cloudflare / Firebase):** Never run production deploy commands, modify routing/edge configs (`vercel.json`, `wrangler.toml`, `firebase.json`), or alter R2/storage buckets without approval.
- **Databases (Supabase / D1 / Firestore / Room DB):** Never run destructive queries (`DROP`, `TRUNCATE`, mass `DELETE`), alter RLS/security rules, or modify schemas/migrations without explicit approval.
- **Proceed Autonomously:** Code formatting, running local builds, lint checks, and unit tests.
- **Ask Explicit Approval First:** Installing/removing dependencies, modifying database schemas/migrations, changing hosting/CI configs, or restructuring project architecture.

## 5. Auto-Detected Verification (Definition of Done)
Before marking any task complete:
1. **Auto-Detect Stack & OS Shell:** Inspect the repo root to identify the stack and active shell (e.g., `.\gradlew.bat` on Windows vs. `./gradlew` on macOS/Linux; `npm`/`pnpm`/`yarn` from lockfiles).
2. **Run Production-Parity Checks:**
   - **Web (Node/TS/JS):** Run lint, typecheck (`tsc --noEmit` if TS), production build (`build` script—never rely solely on `dev`), and unit tests.
   - **Android (Kotlin/Compose):** Run debug/release-parity compile (`assembleDebug` / `compileReleaseKotlin`), `lintDebug`, and `testDebugUnitTest`.
   - **Other Stacks (Python, etc.):** Run the repo's configured linter, typechecker, and test suite.
3. **Edge-Case Audit:** Verify null/empty states, offline/error states, dark mode contrast, responsive breakpoints (mobile → desktop), and one-handed reachability.
4. **Summary:** Provide a concise, plain-English summary of changes, verification results, and edge cases handled.

## 6. Multi-Agent Roles & Model Tiering
- **High-Tier Models (Major Tasks):** Requirement clarification, architecture, complex state, database/schema design, cross-platform logic, and final code reviews.
- **Low-Tier Models (Routine Tasks):** Formatting, boilerplate, minor UI/CSS tweaks, lint fixes, and simple unit tests.
- **Roles:**
  - **UI Agent:** Layouts, Material 3 Expressive styling, animations, theming, and cross-screen ergonomics.
  - **Database Agent:** Models, queries, repositories, and persistence (confirm before schema/RLS changes).
  - **Reviewer Agent:** Audit code in a **fresh conversation** using only the git diff and `AGENTS.md` to catch bugs, hallucinations, and edge cases without confirmation bias.

## 7. Permanent Rollback Checkpoint Rule
- **Trigger:** When the user types `rollback` or asks to restore the saved checkpoint.
- **Target & Lock Rule:** `backup/rollback-checkpoint` (Commit `6179ac00bc424bd1b4bb119c30568229258ed754`; tag `rollback-checkpoint-2026-12-23` on `6e47ac62` is also locked, and tag `rollback-checkpoint` is required if running `scripts/rollback.ps1`). NEVER move, delete, force-update, or overwrite `backup/rollback-checkpoint` or `rollback-checkpoint*` tags unless the user explicitly says `"update rollback checkpoint"`.
- **Mandatory Procedure:**
  1. **Safety Snapshot:** Create `git branch safety/pre-rollback-<yyyyMMdd-HHmmss> HEAD`, and stash any dirty tracked/untracked changes excluding `.env*` and `.venv` (`git stash push -u -m "pre-rollback-<yyyyMMdd-HHmmss>" -- . ":!.env*" ":!.venv"`).
  2. **Clean Restore:** Run `git reset --hard backup/rollback-checkpoint` (or `rollback-checkpoint` if that tag exists). NEVER run `git clean -fdx` or delete/commit `.env`, `.env.local`, or `.venv/`.
  3. **Verify:** Run `git log -1`, `git status`, and `.\.venv\Scripts\python.exe -B -m py_compile main.py`.
  4. **Confirm Remote:** Report the restored commit first and ask explicit approval before updating `origin`/`vercel` (`git push --force-with-lease` or `git revert`).
