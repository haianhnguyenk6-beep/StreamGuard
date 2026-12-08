import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
folder = ROOT / "data" / "incoming"
expected = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
errors = []
for name, meta in expected.items():
    path = folder / name
    if not path.is_file():
        errors.append(f"{name}: missing")
        continue
    if path.stat().st_size != meta["bytes"]:
        errors.append(f"{name}: incorrect size; incomplete ZIP or Git LFS pointer")
        continue
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != meta["sha256"]:
        errors.append(f"{name}: SHA-256 mismatch")
    else:
        print(f"PASS {name}: {digest}")
if errors:
    raise SystemExit("\n".join(errors))
