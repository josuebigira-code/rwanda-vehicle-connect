"""Compile Django .po translation files to binary .mo files.

Works without GNU gettext (msgfmt) on Windows. Usage:
    python tools/compile_messages.py
"""
import ast
import struct
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _read_string(lines, index, prefix):
    first = lines[index].strip()[len(prefix):].strip()
    parts = [ast.literal_eval(first)]
    index += 1
    while index < len(lines) and lines[index].strip().startswith('"'):
        parts.append(ast.literal_eval(lines[index].strip()))
        index += 1
    return "".join(parts), index


def parse_po(path: Path) -> dict:
    entries = {}
    lines = path.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("msgid "):
            msgid, i = _read_string(lines, i, "msgid ")
            while i < len(lines) and not lines[i].strip().startswith("msgstr "):
                i += 1
            if i < len(lines):
                msgstr, i = _read_string(lines, i, "msgstr ")
                if msgstr:
                    entries[msgid] = msgstr
        else:
            i += 1
    return entries


def write_mo(entries: dict, path: Path):
    keys = sorted(entries, key=lambda s: s.encode("utf-8"))
    count = len(keys)
    key_table_offset = 28
    value_table_offset = key_table_offset + 8 * count
    data_offset = value_table_offset + 8 * count

    key_table = b""
    value_table = b""
    data = b""
    for key in keys:
        key_bytes = key.encode("utf-8")
        value_bytes = entries[key].encode("utf-8")
        key_table += struct.pack("<II", len(key_bytes), data_offset + len(data))
        data += key_bytes + b"\x00"
        value_table += struct.pack("<II", len(value_bytes), data_offset + len(data))
        data += value_bytes + b"\x00"

    header = struct.pack("<7I", 0x950412DE, 0, count, key_table_offset, value_table_offset, 0, 0)
    path.write_bytes(header + key_table + value_table + data)


def main():
    count = 0
    for po in sorted((BASE_DIR / "locale").glob("*/LC_MESSAGES/django.po")):
        entries = parse_po(po)
        mo = po.with_suffix(".mo")
        write_mo(entries, mo)
        print(f"{po.relative_to(BASE_DIR)} -> {len(entries)} messages")
        count += 1
    if not count:
        raise SystemExit("No .po files found under locale/.")


if __name__ == "__main__":
    main()
