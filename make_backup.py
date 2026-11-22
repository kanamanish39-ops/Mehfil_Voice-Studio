import json
import shutil
import hashlib
from pathlib import Path

src_root = Path(__file__).resolve().parent
backup_root = src_root / 'backups' / 'v3.4_locked_perfect_audio'

if backup_root.exists():
    shutil.rmtree(backup_root)
backup_root.mkdir(parents=True, exist_ok=True)

# Copy backend
shutil.copytree(src_root / 'backend', backup_root / 'backend', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))

# Copy static
shutil.copytree(src_root / 'static', backup_root / 'static')

# Copy data configs (excluding audio previews)
(backup_root / 'data').mkdir(parents=True, exist_ok=True)
for item in (src_root / 'data').glob('*.json'):
    shutil.copy2(item, backup_root / 'data' / item.name)

# Copy root files
for fname in ['main.py', 'requirements.txt', 'run_server.bat', 'README.md', '.env.example', '.gitignore']:
    p = src_root / fname
    if p.exists():
        shutil.copy2(p, backup_root / fname)

# Compute manifest
manifest = {}
for p in backup_root.rglob('*'):
    if p.is_file() and p.name != 'manifest.json':
        rel = p.relative_to(backup_root).as_posix()
        manifest[rel] = hashlib.sha256(p.read_bytes()).hexdigest()

(backup_root / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
print(f'✅ Snapshot backup created at {backup_root} with {len(manifest)} files.')
