# Safe Rollback Helper for Mehfil Voice Studio
# Restores tracked repository files to the locked `rollback-checkpoint` tag
# while preserving `.env`, `.env.local`, `.venv/`, and creating a safety snapshot.

[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Push-Location $RepoRoot

try {
    $null = git rev-parse --is-inside-work-tree 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "Not inside a Git repository: $RepoRoot"
    }

    $tagRef = "refs/tags/rollback-checkpoint"
    $null = git rev-parse -q --verify $tagRef 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "Git tag 'rollback-checkpoint' was not found. Fetch tags or verify backup/rollback-checkpoint."
    }

    # Ensure secrets or venv are not tracked by Git before running reset --hard
    $trackedSecrets = git ls-files .env .env.local .venv
    if ($trackedSecrets) {
        throw "Refusing rollback: sensitive or venv paths appear tracked in Git: $trackedSecrets"
    }

    $timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $safetyBranch = "safety/pre-rollback-$timestamp"

    git branch $safetyBranch HEAD
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create safety snapshot branch '$safetyBranch'."
    }
    Write-Host "Created safety branch: $safetyBranch" -ForegroundColor Cyan

    # Stash any uncommitted tracked/untracked edits while excluding .env* and .venv
    $dirty = git status --porcelain -- '.' ':!.env*' ':!.venv'
    if ($dirty) {
        git stash push -u -m "pre-rollback-$timestamp" -- '.' ':!.env*' ':!.venv'
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to stash uncommitted changes before rollback."
        }
        Write-Host "Saved uncommitted edits to stash: pre-rollback-$timestamp" -ForegroundColor Cyan
    } else {
        Write-Host "Working tree clean (excluding .env*); no stash needed." -ForegroundColor DarkGray
    }

    git reset --hard rollback-checkpoint
    if ($LASTEXITCODE -ne 0) {
        throw "git reset --hard rollback-checkpoint failed."
    }

    $restoredSha = (git rev-parse HEAD).Trim()
    $restoredSubject = (git log -1 --pretty=%s).Trim()

    $pythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (-not (Test-Path $pythonExe)) {
        $pythonExe = "python"
    }

    & $pythonExe -B -m py_compile main.py
    if ($LASTEXITCODE -ne 0) {
        throw "Verification failed: py_compile main.py exited with code $LASTEXITCODE"
    }

    $envPresent = Test-Path (Join-Path $RepoRoot ".env")
    $envLocalPresent = Test-Path (Join-Path $RepoRoot ".env.local")
    $venvPresent = Test-Path (Join-Path $RepoRoot ".venv")

    Write-Host ""
    Write-Host "Rollback complete!" -ForegroundColor Green
    Write-Host "  Restored SHA     : $restoredSha"
    Write-Host "  Commit message   : $restoredSubject"
    Write-Host "  Safety snapshot  : $safetyBranch"
    Write-Host "  Preserved paths  : .env=$envPresent | .env.local=$envLocalPresent | .venv=$venvPresent"
    Write-Host "  Verify py_compile: main.py OK"
}
finally {
    Pop-Location
}
