import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def matches(path, meta):
    try:
        if not path.is_file() or path.stat().st_size != meta["bytes"]:
            return False
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == meta["sha256"]
    except OSError:
        return False


def locate_archives(root=ROOT, folders=None):
    root = Path(root)
    target = root / "data" / "incoming"
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    if folders is None:
        folders = [root, root.parent, Path.home() / "Downloads"]
        if os.environ.get("USERPROFILE"):
            folders.append(Path(os.environ["USERPROFILE"]) / "Downloads")
        if os.environ.get("STREAMGUARD_DATA_DIR"):
            folders.insert(0, Path(os.environ["STREAMGUARD_DATA_DIR"]))
    folders = list(dict.fromkeys(Path(folder).resolve() for folder in folders))
    results = {}
    for name, meta in manifest.items():
        dest = target / name
        if matches(dest, meta):
            results[name] = "VERIFIED_EXISTING"
            continue
        pattern = re.compile(re.escape(Path(name).stem) + r"(?:\s*\(\d+\))?\.zip", re.IGNORECASE)
        found = None
        for folder in folders:
            try:
                candidates = sorted(folder.iterdir())
            except OSError:
                continue
            for candidate in candidates:
                if pattern.fullmatch(candidate.name) and matches(candidate, meta):
                    found = candidate
                    break
            if found is not None:
                break
        if found is None:
            results[name] = "MISSING_OR_INVALID"
            continue
        if dest.exists():
            results[name] = "INVALID_DESTINATION_REMOVE_OR_RENAME_FIRST"
            continue
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=target, suffix=".partial", delete=False) as out:
                tmp = Path(out.name)
                with found.open("rb") as source:
                    shutil.copyfileobj(source, out, 4 * 1024 * 1024)
            if not matches(tmp, meta):
                raise ValueError("Copied file failed SHA-256")
            if dest.exists():
                raise FileExistsError(str(dest))
            os.replace(tmp, dest)
            results[name] = "COPIED_AND_VERIFIED"
        except (OSError, ValueError) as exc:
            results[name] = f"ERROR: {exc}"
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
    return results


if __name__ == "__main__":
    result = locate_archives()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if all(value in {"VERIFIED_EXISTING", "COPIED_AND_VERIFIED"} for value in result.values()) else 1)
