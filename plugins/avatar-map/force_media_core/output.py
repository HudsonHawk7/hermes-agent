import os
import secrets
from datetime import datetime
from datetime import timezone
from pathlib import Path


def result_path(folder, provider, kind, extension):
    destination = Path(folder).expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return str(destination / f"{provider}_{kind}_{stamp}_{secrets.token_hex(3)}.{extension.lstrip('.')}")


def require_result(path):
    if not Path(path).is_file() or os.path.getsize(path) == 0:
        raise RuntimeError("Generated output is missing or empty")
    return str(Path(path).resolve())
