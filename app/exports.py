"""Find WhatsApp exports in one folder, usually Downloads.

Looks only at file names. A chat is opened when you click it, not before.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app.parser import chat_name

EXPORT_NAME = re.compile(r"WhatsApp Chat (with|-) .+\.(txt|zip)", re.IGNORECASE)


@dataclass(frozen=True)
class Export:
    path: Path
    filename: str  # without the "(1)" a browser adds to a repeated download
    name: str
    saved: datetime


def find_exports(folder: Path) -> list[Export]:
    """The newest export of each chat, newest first."""
    if not folder.is_dir():
        return []
    files = {p.name: p for p in folder.iterdir() if EXPORT_NAME.fullmatch(p.name) and p.is_file()}

    exports = []
    for path in files.values():
        # "Mum (1).txt" is a second download only if "Mum.txt" is there too.
        # Otherwise "(1)" may be part of the chat's real name, so keep it.
        original = re.sub(r" ?\(\d+\)(?=\.\w+$)", "", path.name)
        filename = original if original in files else path.name
        saved = datetime.fromtimestamp(path.stat().st_mtime)
        exports.append(Export(path, filename, chat_name(filename), saved))

    exports.sort(key=lambda e: e.saved, reverse=True)
    newest = {}
    for export in exports:
        newest.setdefault(export.name, export)
    return list(newest.values())
