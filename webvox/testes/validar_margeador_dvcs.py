"""Exercita F4 e P na janela x86. Substitui a gravação no Dosvox por um arquivo temporário."""

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from functools import partial
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import sleep

ROOT = Path(__file__).resolve().parents[1]


def run_webvox():
    sys.path[:0] = [str(ROOT), str(ROOT / "vendor/dvcs")]
    import dvcs
    import app

    data = Path.cwd() / "ajustes.json"
    values = json.loads(data.read_text()) if data.exists() else {}
    read = dvcs.sintAmbiente

    def setting(section, key):
        if section == "WEBVOX" and key in {"MARGEADOR", "PAGINAINICIAL"}:
            return values.get(key, "")
        return read(section, key)

    def save(section, key, value):
        assert section == "WEBVOX"
        values[key] = value
        data.write_text(json.dumps(values))

    dvcs.sintAmbiente = setting
    dvcs.sintGravaAmbiente = save
    sys.argv = ["app.py", "--dados", str(data.parent), "--sem-importar-dosvox", "--perfil-sonoro", "resumido",
                "--registro", str(ROOT / "pesquisa" / sys.argv[1])]
    return app.main()


def exercise(folder, address):
    from desktop_gui import DesktopProcess, isolated_desktop
    from validar_teclado import Trace
    from windows_gui import press, type_text, wait_for, windows

    with isolated_desktop() as desktop:
        preferred = address + "nova.html?origem=P"
        for index in (1, 2, 3):
            log = ROOT / f"pesquisa/margem-dvcs-{index}.jsonl"
            log.unlink(missing_ok=True)
            child = DesktopProcess(desktop, [sys.argv[1], __file__, log.name], folder)
            try:
                hwnd = wait_for(lambda: next((h for h, _, name in windows(child.pid)
                                              if name.casefold() == "dvwincrt"), None))
                trace = Trace(log)
                if index == 1:
                    trace.expect(type="message", text="Menu do Webvox.", speak=False)
                    press(hwnd, 0x73)
                    trace.expect(type="message", text=lambda text: text.startswith("Configuração do Webvox"))
                    sleep(.4)
                    for _ in range(10):
                        press(hwnd, 0x28)
                        sleep(.15)
                    sleep(.3)
                    type_text(hwnd, address)
                    press(hwnd, 0x28)
                    sleep(.3)
                    press(hwnd, 0x24)
                    press(hwnd, 0x2e)
                    type_text(hwnd, "200")
                    press(hwnd, 0x1b)
                    trace.expect(type="message", text="Salvar a configuração do Webvox no dosvox.ini?")
                    type_text(hwnd, "s")
                    settings = folder / "ajustes.json"
                    wait_for(lambda: settings.exists() and "MARGEADOR" in settings.read_text())
                    current = json.loads(settings.read_text())
                    assert current == {"MARGEADOR": "200", "PAGINAINICIAL": address}, current
                    print(current, flush=True)
                elif index == 2:
                    trace.expect(type="reading", text="Margem de teste")
                    type_text(hwnd, "p")
                    first = trace.expect(type="reading", kind="text")
                    lines = [first["text"]]
                    for _ in range(3):
                        press(hwnd, 0x28)
                        lines.append(trace.expect(type="reading", item=first["item"])["text"])
                    assert list(map(len, lines)) == [199, 199, 199, 200]
                    assert " ".join(lines) == ("casa " * 160).strip() + "."
                    press(hwnd, 0x26)
                    trace.expect(type="reading", item=first["item"], text=lines[2])
                    print("Abertura automática e quatro linhas por setas verificadas.", flush=True)
                    type_text(hwnd, "\x1b")
                    trace.expect(type="message", text="Menu do Webvox.")
                    type_text(hwnd, "p")
                    trace.expect(type="audio", event="preferred_address")
                    type_text(hwnd, "\x19" + preferred + "\r")
                    trace.expect(type="audio", event="ok")
                    assert json.loads(settings.read_text()) == {"MARGEADOR": "200", "PAGINAINICIAL": preferred}
                else:
                    trace.expect(type="reading", text="Nova página inicial")
                    print("P substituiu a página de F4 e a nova página abriu após reiniciar.", flush=True)
                type_text(hwnd, "q")
                assert child.wait(15) == 0
            finally:
                child.close()


if __name__ == "__main__":
    if sys.maxsize < 2**32:
        sys.exit(run_webvox())
    with TemporaryDirectory(dir=ROOT / "pesquisa", ignore_cleanup_errors=True) as directory:
        folder = Path(directory)
        html = '<meta charset="utf-8"><title>Margem de teste</title><p>' + ("casa " * 160).strip() + '.</p>'
        (folder / "index.html").write_text(html, encoding="utf8")
        (folder / "nova.html").write_text('<meta charset="utf-8"><title>Nova página inicial</title>', encoding="utf8")
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=directory)) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                exercise(folder, f"http://127.0.0.1:{server.server_port}/")
            finally:
                server.shutdown()
