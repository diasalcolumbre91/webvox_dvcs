"""Mede a resposta de T e confere os retornos ao menu pela janela DVCS real."""

from pathlib import Path
from statistics import mean
import sys
from tempfile import TemporaryDirectory
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_gui import DesktopProcess, direct_children, isolated_desktop
from validar_teclado import ROOT, Trace
from windows_gui import press, type_text, wait_for, windows


def returned(trace):
    # Nenhuma tecla entre a resposta da opção e a pergunta gravada do menu.
    start = trace.cursor
    prompt = trace.expect(type="audio_started", event="menu_choice", file="som/Webvox/Wbqualop.wav")
    trace.expect(type="cue_finished", event="menu_choice", sequence=prompt["sequence"])
    trace.expect(type="message", text="Menu do Webvox.", speak=False)
    events = trace.events()[start:trace.cursor]
    assert not any(e.get("speak") or e.get("event") == "liane" for e in events), events
    assert [e["event"] for e in events if e["type"] == "audio_started"] == ["menu_choice"]


def measure(hwnd, trace, repeat):
    ready_times = []
    input_times = []
    for _ in range(repeat):
        before = monotonic()
        type_text(hwnd, "t")
        sent = monotonic()
        type_text(hwnd, "\x1b")
        trace.expect(type="key", key="74")
        ready = trace.expect(type="address_ready")
        trace.expect(type="audio_started", event="address", file="som/Webvox/Wbpagtra.wav")
        trace.expect(type="audio_interrupted", event="address")
        trace.expect(type="address_edit", pending=True)
        end = trace.expect(type="edit_end", key="1b")
        ready_times.append(1000 * (ready["time"] - before))
        input_times.append(1000 * (end["time"] - sent))
        trace.expect(type="audio_started", event="cancel", file="som/Webvox/Wbdesist.wav")
        trace.expect(type="cue_finished", event="cancel")
        returned(trace)
    for name, times in (("T até campo visível", ready_times), ("Escape até saída do editor", input_times)):
        print(f"{name}, {repeat} vezes, média {mean(times):.2f} ms, máximo {max(times):.2f} ms", flush=True)
        assert min(times) >= 0 and max(times) < 100, times


def test_menu(folder, interpreter=None, *, silent=False):
    log = ROOT / "pesquisa" / ("menu-sem-eco.jsonl" if silent else "retorno-menu.jsonl")
    log.unlink(missing_ok=True)
    args = [interpreter, ROOT / "app.py"] if interpreter else [ROOT / "dist/Webvox/Webvox.exe"]
    if silent:
        args = [interpreter, Path(__file__).resolve(), "--executar-sem-eco"]
    args.extend(["--dados", folder, "--registro", log, "--sem-importar-dosvox", "--perfil-sonoro", "normal"])
    with isolated_desktop() as desktop:
        child = DesktopProcess(desktop, args, folder)
        try:
            def window():
                processes = [child.pid] if interpreter else direct_children(child.pid)
                return next((h for pid in processes for h, _, cls in windows(pid) if cls.casefold() == "dvwincrt"), None)
            hwnd = wait_for(window, timeout=20)
            trace = Trace(log)
            trace.expect(type="message", text="Menu do Webvox.")
            measure(hwnd, trace, 5)
            press(hwnd, 0x28)
            trace.expect(type="menu_open", label="Menu do Webvox")
            press(hwnd, 0x1B)
            trace.expect(type="menu_close", label="Menu do Webvox", index=-1)
            returned(trace)
            for answer in ("\x1b", "n"):
                type_text(hwnd, "\x1b")
                trace.expect(type="cue_finished", event="confirm_exit")
                trace.expect(type="message", text=lambda t: t.startswith("Sair do Webvox?"), speak=False)
                type_text(hwnd, answer)
                returned(trace)
            type_text(hwnd, "t")
            trace.expect(type="key", key="74")
            start = trace.cursor
            trace.expect(type="address_ready")
            echo = next(e["echo_option"] for e in trace.events() if e["type"] == "audio_profile")
            if silent:
                assert not echo
            echoed = [e["key"] for e in trace.events()[start:trace.cursor] if e["type"] == "option_echo"]
            assert echoed == (["74"] if echo else []), echoed
            trace.expect(type="cue_finished", event="address")
            type_text(hwnd, "\x1b")
            trace.expect(type="cue_finished", event="cancel")
            returned(trace)
            # A primeira letra do caminho já chega durante a gravação.
            page = Path(folder) / "inicio.html"
            page.write_text("<title>Entrada imediata</title><p>Conteudo</p>", encoding="utf-8")
            type_text(hwnd, "t" + page.as_uri() + "\r")
            trace.expect(type="audio_interrupted", event="address")
            trace.expect(type="reading", kind="title", text="Entrada imediata")
            type_text(hwnd, "\x1b")
            trace.expect(type="key", key="1b")
            returned(trace)
            type_text(hwnd, "\x1b")
            trace.expect(type="audio_started", event="confirm_exit")
            type_text(hwnd, "s")
            trace.expect(type="audio", event="exit")
            assert child.wait(15) == 0
            assert not any(e["type"] == "audio_error" for e in trace.events())
            print("Menu, confirmação, campo de endereço, interrupção e retorno da leitura passaram.", flush=True)
        finally:
            child.close()


def run_without_echo():
    # Altera somente a leitura desta chave no processo descartável de teste.
    import runpy
    sys.path[:0] = [str(ROOT), str(ROOT / "vendor/dvcs")]
    import dvcs
    read_ini = dvcs.sintAmbiente
    dvcs.sintAmbiente = lambda section, key: (
        "Não" if (section, key) == ("DOSVOX", "ECOAROPCAO") else read_ini(section, key))
    del sys.argv[1]
    runpy.run_path(str(ROOT / "app.py"), run_name="__main__")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--executar-sem-eco"]:
        run_without_echo()
    else:
        with TemporaryDirectory(dir=ROOT / "pesquisa", ignore_cleanup_errors=True) as temp:
            test_menu(temp, sys.argv[1] if len(sys.argv) > 1 else None, silent="--sem-eco" in sys.argv)
