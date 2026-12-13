"""Confere o portátil e permite validar a fila de áudio e o instalador em uma pasta temporária."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from platform import architecture
from queue import Queue
import py_compile
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
PORTABLE = ROOT / "dist/Webvox"
ARCHIVE = PORTABLE / "webvox.pyz"


def verify_zip():
    files = {path.relative_to(PORTABLE.parent).as_posix(): path for path in PORTABLE.rglob("*") if path.is_file()}
    guide = "Como pesquisar no Google.txt"
    files[guide] = PORTABLE.parent / guide
    assert files[guide].read_bytes() == (ROOT / "docs" / guide).read_bytes()
    with ZipFile(ROOT / "dist/Webvox-portatil-x86.zip") as package:
        assert len(package.namelist()) == len(files)
        assert set(package.namelist()) == files.keys()
        for name, path in files.items():
            assert package.read(name) == path.read_bytes(), name
    for path in [ROOT / "README.md", *ROOT.glob("*.js"), *(ROOT / "docs").glob("*")]:
        if path.is_file():
            assert path.read_bytes() == (PORTABLE / path.relative_to(ROOT)).read_bytes(), path
    print(f"ZIP idêntico ao portátil nos {len(files) - 1} arquivos e no guia avulso. Documentação e JavaScript conferidos.",
          flush=True)


def verify_bytecode():
    sources = {("__main__" if p.name == "app.py" else p.stem) + ".pyc": p for p in ROOT.glob("*.py")}
    with TemporaryDirectory(dir=ROOT / "pesquisa") as directory, ZipFile(ARCHIVE) as packaged:
        assert set(packaged.namelist()) == sources.keys()
        for name, source in sources.items():
            compiled = Path(directory) / name
            py_compile.compile(str(source), cfile=str(compiled), dfile=source.name, doraise=True)
            assert packaged.read(name) == compiled.read_bytes(), name
    print(f"{len(sources)} módulos conferidos por recompilação com CPython x86.", flush=True)


def verify_waves():
    with ZipFile(ROOT / "pesquisa/downloads/webvox.zip") as legacy:
        reference = {name.replace("\\", "/").casefold(): sha256(legacy.read(name)).digest()
                     for name in legacy.namelist() if name.casefold().endswith(".wav")}
    assert len(reference) == 243
    for name in ("button.wav", "boxchecked.wav", "boxunchecked.wav"):
        reference["som/somtags/controles/" + name] = sha256((ROOT.parent / name).read_bytes()).digest()
    waves = sorted((PORTABLE / "som").rglob("*.wav"))
    assert len(waves) == len(reference)
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "Instale o FFmpeg com o Scoop."

    def verify(path):
        key = path.relative_to(PORTABLE).as_posix().casefold()
        assert sha256(path.read_bytes()).digest() == reference[key], key
        subprocess.run([ffmpeg, "-v", "error", "-threads", "1", "-xerror", "-i", str(path), "-f", "null", "-"],
                       check=True, timeout=25, creationflags=subprocess.CREATE_NO_WINDOW)

    with ThreadPoolExecutor(max_workers=8) as workers:
        list(workers.map(verify, waves))
    print(f"{len(waves)} WAV idênticos às origens e decodificados pelo FFmpeg.", flush=True)
    return waves


def test_interruptions(waves):
    sys.path.insert(0, str(ARCHIVE))
    from audio_windows import WaveQueue
    from sons import wav_duration

    acknowledgements = Queue()

    def trace(name, **data):
        if name in ("audio_device", "audio_error"):
            acknowledgements.put(data)

    channel = WaveQueue(trace)
    try:
        channel.prepare((PORTABLE / "som/Somtags/Tchi.wav").read_bytes())
        for path in waves:
            sequence = channel.submit(path.read_bytes(), event="validation", duration_cue=wav_duration(path))
            reply = acknowledgements.get(timeout=4)
            assert reply.get("sequence") == sequence and reply.get("accepted"), (path, reply)
            channel.submit(None)
    finally:
        channel.close()
    print(f"O WinMM aceitou os {len(waves)} WAV na fila do portátil. Cada reprodução foi interrompida após o aceite.")


def verify_installer():
    # O Python x86 isolado pelo arquivo ._pth não inclui a pasta do script.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from validar_executavel import browser_fixture, install, test_webview_dialogs
    from validar_janela_webview2 import exercise_hidden_window
    from validar_recuperacao_webview2 import ignored_key_during_recovery, repeated_failure

    research = ROOT / "pesquisa"
    files = [path.relative_to(PORTABLE) for path in PORTABLE.rglob("*") if path.is_file()]
    with TemporaryDirectory(dir=research, prefix="instalacao-", ignore_cleanup_errors=True) as directory:
        data = Path(directory)
        with install(PORTABLE.parent / "Webvox-Setup.exe", data / "Webvox instalado") as folder:
            for relative in files:
                assert (folder / relative).read_bytes() == (PORTABLE / relative).read_bytes(), relative
            print(f"Os {len(files)} arquivos do portátil conferem com a instalação temporária.", flush=True)
            exercise_hidden_window(folder, data, research / "instalacao-leitura-oculta.jsonl")
            test_webview_dialogs(folder, data, research / "instalacao-dialogos.jsonl")
            with browser_fixture(folder, data, research / "instalacao-recuperacao.jsonl", "elos") as (hwnd, trace, _):
                repeated_failure(hwnd, trace, data)
            log = research / "instalacao-tecla-na-retomada.jsonl"
            with browser_fixture(folder, data, log, "elos?retomada", profile="normal") as (hwnd, trace, server):
                ignored_key_during_recovery(hwnd, trace, server, data)
        assert not (folder / "Webvox.exe").exists()
    print("Leitura, diálogos e três recuperações na instalação temporária verificados. Cópia de teste desinstalada.")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--fila", action="store_true", help="Exercitar o dispositivo de áudio após a auditoria.")
    parser.add_argument("--instalador", action="store_true", help="Instalar, conferir e desinstalar em pasta temporária.")
    options = parser.parse_args()
    assert architecture()[0] == "32bit", "Execute com o Python x86 do projeto."
    with ThreadPoolExecutor(max_workers=3) as pool:
        archive = pool.submit(verify_zip)
        modules = pool.submit(verify_bytecode)
        signals = pool.submit(verify_waves)
        archive.result()
        modules.result()
        files = signals.result()
    if options.fila:
        test_interruptions(files)
    if options.instalador:
        verify_installer()
