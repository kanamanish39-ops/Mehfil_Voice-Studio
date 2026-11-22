"""
Mehfil Voice Studio - 1-Click Restore Script
Restores the exact locked v3.4 release (Perfect Human Shayar Audio Engine with Strict Indian Roster & Cadence).
"""

import sys
import shutil
import hashlib
import json
from pathlib import Path

def restore_locked_version():
    root = Path(__file__).resolve().parent
    backup_dir = root / "backups" / "v3.4_locked_perfect_audio"

    if not backup_dir.exists():
        print(f"❌ Error: Backup directory not found at {backup_dir}")
        sys.exit(1)

    manifest_file = backup_dir / "manifest.json"
    if not manifest_file.exists():
        print(f"❌ Error: manifest.json not found in {backup_dir}")
        sys.exit(1)

    print("==================================================================")
    print("🌙 Mehfil Voice Studio: Restoring Locked v3.4 Perfect Audio Release")
    print("==================================================================")

    # 1. Restore backend directory
    print("📦 Restoring backend/...")
    if (root / "backend").exists():
        shutil.rmtree(root / "backend")
    shutil.copytree(backup_dir / "backend", root / "backend")

    # 2. Restore static directory
    print("🎨 Restoring static/...")
    if (root / "static").exists():
        shutil.rmtree(root / "static")
    shutil.copytree(backup_dir / "static", root / "static")

    # 3. Restore data files
    print("📊 Restoring data configs...")
    (root / "data").mkdir(parents=True, exist_ok=True)
    for json_file in (backup_dir / "data").glob("*.json"):
        shutil.copy2(json_file, root / "data" / json_file.name)

    # 4. Restore root files
    print("⚙️ Restoring main.py & root scripts...")
    for fname in ["main.py", "requirements.txt", "run_server.bat", "README.md", ".gitignore"]:
        src = backup_dir / fname
        if src.exists():
            shutil.copy2(src, root / fname)

    # 5. Verify integrity against manifest
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    verified_count = 0
    mismatches = []

    for rel_path, expected_hash in manifest.items():
        target = root / rel_path
        if not target.exists():
            mismatches.append(f"Missing: {rel_path}")
            continue
        actual_hash = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual_hash == expected_hash:
            verified_count += 1
        else:
            mismatches.append(f"Hash mismatch: {rel_path}")

    print("------------------------------------------------------------------")
    if mismatches:
        print(f"⚠️ Warnings during restore: {len(mismatches)} files had issues:")
        for m in mismatches:
            print(f"   - {m}")
    else:
        print(f"✅ Success! All {verified_count} files restored and verified with 100% integrity.")
    print("✨ Locked v3.4 Perfect Audio Engine restored successfully.")
    print("==================================================================")

if __name__ == "__main__":
    restore_locked_version()
