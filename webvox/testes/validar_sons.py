"""Audita os WAV do ZIP original e testa a reprodução Windows de cada arquivo."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sons import SoundLibrary, SoundPlayer


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def original_files(archive):
    with ZipFile(archive) as zip_file:
        return {name.replace("\\", "/").casefold(): sha256(zip_file.read(name))
                for name in zip_file.namelist() if name.casefold().endswith(".wav")}


def verify(path, library, originals, ffmpeg):
    relative = library.relative(path)
    digest = sha256(path.read_bytes())
    matches = digest == originals.get(relative.casefold())
    decode = subprocess.run(
        [ffmpeg, "-v", "error", "-threads", "1", "-xerror", "-i", str(path), "-f", "null", "-"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=25,
        encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return relative, digest, matches, decode.returncode == 0, decode.stderr.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origem", type=Path, default=ROOT / "pesquisa" / "downloads" / "webvox.zip")
    parser.add_argument("--csv", type=Path, default=ROOT / "docs" / "teste-sons.csv")
    args = parser.parse_args()
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        parser.error("FFmpeg ausente. Instale com scoop install ffmpeg.")
    originals = original_files(args.origem)
    for name, digest in {
        "button": "8cfda6400ea10e086d3c9e2220175fe9b8ccecd651c598a289e5fb96de8afbce",
        "boxchecked": "9da1896c47ad2075da39782516be919f3eea05629fd91a7af2dbb8ea149ada5f",
        "boxunchecked": "d88b572b3e2d745bdc645133cc00265b49dd1895ba9909e25ab60606f5f8856d",
    }.items():
        originals[f"som/somtags/controles/{name}.wav"] = digest
    library = SoundLibrary(ROOT)
    received = {library.relative(path).casefold() for path in library.files}
    if received != originals.keys():
        parser.error("O conjunto de WAV distribuídos diverge dos arquivos fornecidos.")
    player = SoundPlayer(library, lambda *_args, **_kwargs: None)
    workers = min(24, os.cpu_count() or 1)
    header = ("arquivo", "sha256", "igual_a_origem", "decodificado_ffmpeg", "erro_ffmpeg",
              "reproduzido_winmm", "segundos")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = [pool.submit(verify, path, library, originals, ffmpeg) for path in library.files]
        totals = [0, 0, 0]
        with args.csv.open("w", encoding="utf-8", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(header)
            for index, (path, future) in enumerate(zip(library.files, results, strict=True), start=1):
                verification = future.result()
                started = monotonic()
                played = player.play(path, "validation")
                duration = monotonic() - started
                writer.writerow((*verification, played, f"{duration:.3f}"))
                out.flush()
                for position, result in enumerate((*verification[2:4], played)):
                    totals[position] += int(result)
                if index % 25 == 0 or index == len(results):
                    print(f"{index}/{len(results)} WAV testados.", flush=True)
    print(f"Idênticos à origem: {totals[0]}. Decodificados: {totals[1]}. Reproduzidos: {totals[2]}.")
    return 0 if all(total == len(library.files) for total in totals) else 1


if __name__ == "__main__":
    raise SystemExit(main())
