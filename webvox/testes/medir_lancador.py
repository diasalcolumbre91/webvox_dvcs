"""Valida o lançador x86 no Windows e mede as instruções Go exercitadas."""

import os
from pathlib import Path
from shutil import copy2, copytree
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from desktop_gui import DesktopProcess, isolated_desktop
from empacotar import RESEARCH, ROOT, SETUP, pe_i386
from windows_gui import USER, wait_for, windows


def launch(executable, counters, expected, *args):
    with isolated_desktop() as desktop:
        env = {**os.environ, "GOCOVERDIR": str(counters)}
        child = DesktopProcess(desktop, [executable, *args], executable.parent, env)
        try:
            if expected:
                def error_dialog():
                    return next((hwnd for hwnd, title, name in windows(child.pid)
                                 if title == "Webvox" and name == "#32770"), None)

                hwnd = wait_for(error_dialog)
                assert USER.PostMessageW(hwnd, 0x0010, 0, 0), "Não foi possível fechar o aviso do lançador."
            assert child.wait(15) == expected
        finally:
            child.close()


def main():
    portable = ROOT / "dist/Webvox"
    if not (portable / "runtime/pythonw.exe").is_file():
        raise RuntimeError("Gere a edição portátil com instalacao/empacotar-exe.ps1 antes do ensaio.")
    with TemporaryDirectory(prefix="webvox-cobertura-lancador-") as temporary:
        work = Path(temporary)
        counters = work / "contadores"
        counters.mkdir()
        folder = work / "Webvox de teste"
        folder.mkdir()
        executable = folder / "Webvox.exe"
        platform = {**os.environ, "GOOS": "windows", "GOARCH": "386", "CGO_ENABLED": "0"}
        subprocess.run(["go", "build", "-cover", "-trimpath", "-ldflags=-H=windowsgui",
                        "-o", executable, SETUP / "lancador.go"], env=platform, check=True)
        assert pe_i386(executable)

        copytree(portable / "runtime", folder / "runtime")
        marker = work / "argumentos.txt"
        args = ["página com espaços", "segundo endereço"]
        with ZipFile(folder / "webvox.pyz", "w") as app:
            app.writestr("__main__.py", "import sys\nfrom pathlib import Path\n"
                         "Path(sys.argv[1]).write_text('\\n'.join(sys.argv[3:]), encoding='utf-8')\n"
                         "raise SystemExit(int(sys.argv[2]))\n")
        launch(executable, counters, 0, marker, "0", *args)
        assert marker.read_text(encoding="utf-8").splitlines() == args
        launch(executable, counters, 7, marker, "7", *args)

        without_runtime = work / "Webvox sem runtime"
        without_runtime.mkdir()
        launch(copy2(executable, without_runtime / executable.name), counters, 1)
        report = RESEARCH / "cobertura-lancador.txt"
        subprocess.run(["go", "tool", "covdata", "textfmt", f"-i={counters}", f"-o={report}"], check=True)

    total = covered = 0
    for block in report.read_text(encoding="utf-8").splitlines()[1:]:
        _, statements, count = block.rsplit(maxsplit=2)
        total += int(statements)
        covered += int(statements) if int(count) else 0
    print(f"lancador.go, instruções: {covered}/{total} ({100 * covered / total:.2f}%).")
    return int(covered * 100 <= total * 90)


if __name__ == "__main__":
    raise SystemExit(main())
