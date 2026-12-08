"""Installation identity shared by local launcher and container (via ./data mount).

This identifier is NOT a password or authentication credential. It only
prevents START_ALL from confusing a different running StreamGuard project with
this one when port 5000 is occupied.
"""
from __future__ import annotations
import os
from pathlib import Path
import secrets
import time


def get_instance_id(root: Path) -> str:
    path=Path(root)/'data'/'instance.id'
    path.parent.mkdir(parents=True,exist_ok=True)
    try:
        fd=os.open(str(path),os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd,'w',encoding='ascii') as f:
            f.write(secrets.token_hex(16))
            f.flush()

    for _ in range(20):
        try:
            value=path.read_text(encoding='ascii').strip()
        except (OSError,UnicodeError):
            value=''
        if len(value)==32 and all(c in '0123456789abcdef' for c in value):
            return value
        time.sleep(.025)
    raise RuntimeError('Cannot initialize StreamGuard instance identity: '+str(path))
