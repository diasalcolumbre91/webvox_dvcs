"""Executa a sondagem x86 do Google com o WebView2 em um desktop separado."""

import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
from shutil import copy2
from statistics import mean
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_gui import DesktopProcess, isolated_desktop
from validar_teclado import Trace
from windows_gui import press, type_text, wait_for, windows


ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "pesquisa/webview2-google"


class RecordedPage:
    """Entrega ao DVCS a representação capturada pelo extrator no WebView2."""

    capabilities = {"browserVersion": "WebView2 (mapa gravado)"}

    def __init__(self, page):
        self.page = page

    def navigate(self, address):
        assert address == self.page["url"]

    def snapshot(self, *, timeout=25, since=None):
        return self.page if since is None else None

    def handle(self):
        return "mapa-google"


def read_with_dvcs(file, log, data):
    sys.path.insert(0, str(ROOT))
    import app

    page = json.loads(file.read_text(encoding="utf-8-sig"))
    arguments = [str(ROOT / "app.py"), "--dados", str(data), "--sem-importar-dosvox",
                 "--perfil-sonoro", "normal", "--registro", str(log), page["url"]]
    with patch.object(app, "Browser", return_value=nullcontext(RecordedPage(page))), patch.object(sys, "argv", arguments):
        return app.main()


def compile_probe(sdk, output):
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework/v4.0.30319/csc.exe"
    assembly = sdk / "lib/net462"
    core = assembly / "Microsoft.Web.WebView2.Core.dll"
    forms = assembly / "Microsoft.Web.WebView2.WinForms.dll"
    executable = output / "Sonda.exe"
    subprocess.run([compiler, "/nologo", "/platform:x86", "/target:winexe", f"/out:{executable}",
                    f"/reference:{core}", f"/reference:{forms}", ROOT / "testes/SondaGoogleWebView2.cs"], check=True)
    for dependency in (core, forms, sdk / "runtimes/win-x86/native/WebView2Loader.dll"):
        copy2(dependency, output)
    return executable


def exercise_dvcs(desktop, python, snapshot, data):
    page = json.loads(snapshot.read_text(encoding="utf-8-sig"))
    log = PROBE / "dvcs-google.jsonl"
    log.unlink(missing_ok=True)
    child = DesktopProcess(desktop, [python, "-X", "utf8", __file__, "--ler-mapa", snapshot, log, data], data)
    try:
        def find_window():
            return next((hwnd for hwnd, _, name in windows(child.pid) if name.casefold() == "dvwincrt"), None)

        hwnd = wait_for(find_window, timeout=25)
        trace = Trace(log)
        speech = trace.expect(type="speech")
        assert not speech["configured"] or speech["active"], speech
        title = page["items"][0]["text"]
        trace.expect(type="reading", text=title)
        press(hwnd, 0x23)
        trace.expect(type="reading", text="Fim da página")

        controls = [page["items"][index] for index in reversed(page["controls"][-24:])]
        assert len(controls) == 24 and any(item["kind"] == "link" for item in controls)
        starting_at = monotonic()
        presses = []
        for index in range(len(controls)):
            target = starting_at + 0.010 * index
            while (remaining := target - monotonic()) > 0:
                if remaining > 0.002:
                    sleep(remaining - 0.001)
            presses.append(press(hwnd, 0x08))

        timings = []
        dispatch = []
        for sent, control in zip(presses, controls, strict=True):
            key = trace.expect(type="key", key="08")
            chosen = trace.expect(type="reading", item=control["id"], text=control["text"])
            timings.append((chosen["time"] - sent) * 1000)
            dispatch.append((chosen["time"] - key["time"]) * 1000)
        trace.expect(type="message", text=controls[-1]["text"], speak=True)
        type_text(hwnd, "q")
        assert child.wait(15) == 0
        print(f"DVCS, mapa real do Google: {len(controls)} Backspaces. Média {mean(timings):.2f} ms, "
              f"pico {max(timings):.2f} ms até ler o item. Após receber a tecla: média {mean(dispatch):.2f} ms, "
              f"pico {max(dispatch):.2f} ms. Síntese ativa: {speech['active']}.", flush=True)
        assert min(timings) >= 0 and max(timings) <= 4 and mean(timings) <= 0.60, timings
    finally:
        child.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", type=Path, default=PROBE / "sdk", help="SDK oficial do WebView2 descompactado")
    parser.add_argument("--formulario", action="store_true", help="abrir a página do Google e enviar o formulário")
    parser.add_argument("--python-x86", type=Path, help="executar o DVCS x86 com o mapa extraído da busca")
    parser.add_argument("--reusar-mapa", action="store_true", help="repetir a leitura DVCS com a captura anterior")
    parser.add_argument("--ler-mapa", type=Path, nargs=3, help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.ler_mapa:
        return read_with_dvcs(*options.ler_mapa)
    name = "resultado-formulario.txt" if options.formulario else "resultado-endereco.txt"
    log = PROBE / name
    snapshot = PROBE / "pagina-google.json"
    if options.reusar_mapa and (options.python_x86 is None or not snapshot.is_file()):
        parser.error("--reusar-mapa requer --python-x86 e uma captura anterior.")
    with TemporaryDirectory(prefix="webvox-webview2-", ignore_cleanup_errors=True) as folder:
        output = Path(folder)
        code = 0
        if not options.reusar_mapa:
            log.unlink(missing_ok=True)
            executable = compile_probe(options.sdk.resolve(), output)
            command = [executable, output / "perfil", log, ROOT / "pagina.js",
                       "--formulario" if options.formulario else "--endereco", snapshot]
            with isolated_desktop() as desktop:
                child = DesktopProcess(desktop, command, output)
                try:
                    code = child.wait(35)
                finally:
                    child.close()
        if code == 0 and options.python_x86:
            with isolated_desktop() as desktop:
                exercise_dvcs(desktop, options.python_x86.resolve(), snapshot, output)
    if not options.reusar_mapa and log.is_file():
        print(log.read_text(encoding="utf-8-sig"), end="")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
