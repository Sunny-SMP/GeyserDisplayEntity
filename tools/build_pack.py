"""Zip pack/ into packs/GeyserDisplayEntityPack.mcpack, with fixed timestamps so unchanged content zips identically.

The manifest version is when the pack's inputs last changed, as YYYY.MMDD.HHMM in UTC (the scheme of Sunny's packer,
BedrockVersion.kt): the newest first-parent commit touching them, or the newest modification time among uncommitted
files (now, if one was deleted or renamed). Bedrock ignores a pack whose version isn't higher than one it has with
the same UUID, so the version must only ever increase; a content hash didn't.

Run tools/block_renderer/generate.py first: it writes the block renderer's textures and generated pack files.
"""
import json
import os
import subprocess
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import zopfli.png
import zopfli.zlib

root = Path(__file__).resolve().parents[1]
pack = root / "pack"
out = root / "packs/GeyserDisplayEntityPack.mcpack"
files = sorted(p for p in pack.rglob("*") if p.is_file())

# What the pack is made from. The generated textures are gitignored, so generate.py stands in for them; the built
# .mcpack is output, not input
INPUTS = ["--", "pack", "tools/block_renderer", "tools/text_renderer", "tools/atlas.py", "tools/build_pack.py", ":(exclude)*.md", ":(exclude)**/__pycache__"]


def git(*args):
    result = subprocess.run(["git", *args], cwd=root, capture_output=True)
    return result.stdout.decode() if result.returncode == 0 else None


def inputs_changed_at():
    """When the pack's inputs last changed, as a UTC datetime; None without git."""
    committed = (git("log", "-1", "--first-parent", "--format=%ct", *INPUTS) or "").strip()
    if not committed.isdigit():
        return None
    latest = datetime.fromtimestamp(int(committed), timezone.utc)
    status = git("status", "--porcelain", "-z", "--untracked-files=all", *INPUTS)
    if status is None:
        return latest
    # -z: a rename or copy is followed by one more entry, its source path, with no "XY " in front
    entries = iter(e for e in status.split("\0") if e)
    for entry in entries:
        if len(entry) < 4:
            continue
        code, file = entry[:2], root / entry[3:]
        if "R" in code or "C" in code:
            next(entries, None)
        # A deleted or renamed file has no modification time saying when the pack changed, so it changed now
        if "D" in code or "R" in code or not file.exists():
            return datetime.now(timezone.utc)
        latest = max(latest, datetime.fromtimestamp(file.stat().st_mtime, timezone.utc))
    return latest


def manifest_version(time):
    """
    [YYYY, MMDD, HHMM] in UTC. Bedrock keeps each part in 16 bits and disconnects a client sent one above 65535 while
    joining, so this stops at minutes (HHMMSS passes 65535 from 06:55:36 on).
    """
    return [time.year, time.month * 100 + time.day, time.hour * 100 + time.minute]


changed = inputs_changed_at()
if changed is None:
    raise SystemExit("build_pack.py needs git to version the pack")
version = manifest_version(changed)


class Deflated:
    """Hands zipfile data that zopfli has already deflated, in place of its own compressor."""
    def __init__(self, data):
        self.data = data

    def compress(self, _):
        return b""

    def flush(self):
        return self.data


def content(path):
    """What the pack holds for a file, and the same deflated, or None if deflating it again wouldn't help."""
    data = path.read_bytes()
    if path.suffix == ".png":  # compressed already, so the zip stores it as is
        smallest = zopfli.png.optimize(data)
        # Not as greyscale (colour type 0 or 4), which Bedrock isn't known to read
        return data if smallest[25] in (0, 4) else smallest, None
    if path.suffix == ".json":  # less for clients to read
        document = json.loads(data)
        if path.name == "manifest.json" and path.parent == pack:
            document["header"]["version"] = version
            for module in document["modules"]:
                module["version"] = version
        data = json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode()
    return data, zopfli.zlib.compress(data)[2:-4]  # without zlib's header and checksum


with ThreadPoolExecutor(os.cpu_count()) as pool:  # zopfli lets other threads run
    contents = list(pool.map(content, files))

with zipfile.ZipFile(out, "w") as z:
    for path, (data, deflated) in zip(files, contents):
        info = zipfile.ZipInfo(path.relative_to(pack).as_posix(), date_time=(2024, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED if deflated else zipfile.ZIP_STORED
        with z.open(info, "w") as file:
            if deflated:
                file._compressor = Deflated(deflated)
            file.write(data)
print(f"{out} ({out.stat().st_size // 1024} KiB, version {'.'.join(map(str, version))})")
