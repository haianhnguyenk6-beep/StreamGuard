import hashlib
import json
from pathlib import Path

from prepare_datasets import locate_archives


def setup_data(tmp_path):
    root = tmp_path / "StreamGuard"
    incoming = root / "data" / "incoming"
    incoming.mkdir(parents=True)
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    content = b"test archive content"
    name = "Online Retail.zip"
    (incoming / "manifest.json").write_text(json.dumps({
        name: {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    }), encoding="utf-8")
    return root, incoming, downloads, name, content


def test_locate_suffix_and_idempotency(tmp_path):
    root, incoming, downloads, name, content = setup_data(tmp_path)
    (downloads / "Online Retail(1).zip").write_bytes(content)
    assert locate_archives(root, [downloads])[name] == "COPIED_AND_VERIFIED"
    assert (incoming / name).read_bytes() == content
    assert locate_archives(root, [downloads])[name] == "VERIFIED_EXISTING"


def test_reject_corrupt_candidate(tmp_path):
    root, incoming, downloads, name, content = setup_data(tmp_path)
    (downloads / name).write_bytes(b"x" * len(content))
    assert locate_archives(root, [downloads])[name] == "MISSING_OR_INVALID"
    assert not (incoming / name).exists()


def test_preserve_existing_invalid_destination(tmp_path):
    root, incoming, downloads, name, content = setup_data(tmp_path)
    (incoming / name).write_bytes(b"existing invalid")
    (downloads / name).write_bytes(content)
    assert locate_archives(root, [downloads])[name] == "INVALID_DESTINATION_REMOVE_OR_RENAME_FIRST"
    assert (incoming / name).read_bytes() == b"existing invalid"


def test_skip_wrong_duplicate_and_find_correct(tmp_path):
    root, incoming, downloads, name, content = setup_data(tmp_path)
    (downloads / name).write_bytes(b"wrong")
    (downloads / "Online Retail(2).zip").write_bytes(content)
    assert locate_archives(root, [downloads])[name] == "COPIED_AND_VERIFIED"
    assert (incoming / name).read_bytes() == content
