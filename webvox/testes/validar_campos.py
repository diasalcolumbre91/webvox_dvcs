"""Testa o menu do portátil, a digitação contínua e a saída por setas sem submeter o formulário."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

from desktop_gui import DesktopProcess, direct_children, isolated_desktop
from validar_teclado import ROOT, Trace
from windows_gui import press, type_text, wait_for, windows


def expect_cue(trace, event, **details):
    start = trace.expect(type="audio_started", event=event, **details)
    done = trace.expect(type="cue_finished", event=event, sequence=start["sequence"])
    return start, done


def expect_editor(trace, value):
    selected = trace.expect(type="reading", kind="edit", text=("Pesquisar", "Search"))
    begin = trace.cursor
    typing = "tag:normal:INPUT"
    start, done = expect_cue(trace, typing, file="som/Somtags/Digitar.wav")
    if not value:
        _, done = expect_cue(trace, "empty_field")
    trace.expect(type="message", text=lambda t: selected["text"] in t and value in t, speak=True)
    ready = trace.expect(type="edit_start", multiline=False)
    cues = [e["event"] for e in trace.events()[begin:trace.cursor] if e["type"] == "audio_started"
            and e["event"] in {typing, "empty_field"}]
    assert cues == ([typing] if value else [typing, "empty_field"]), cues
    before = (start["time"] - selected["time"]) * 1000
    after = (ready["time"] - done["time"]) * 1000
    total = (ready["time"] - selected["time"]) * 1000
    print(f"{len(value)} caracteres. Antes do som {before:.2f} ms, depois {after:.2f} ms, total {total:.2f} ms", flush=True)
    assert before < 100 and after < 100
    return ready


def boundary(hwnd, trace, key, position, length):
    press(hwnd, key)
    trace.expect(type="edit_boundary", position=position, length=length)
    expect_cue(trace, "edit_boundary")


def erase(hwnd, trace, key, event, message):
    sent = time.monotonic()
    type_text(hwnd, key)
    feedback = trace.expect(type=("audio_started", "message"), time=lambda t: t >= sent)
    if feedback.get("event") == "liane":  # A leitura do rótulo ainda podia estar iniciando.
        trace.expect(type="audio_stop_requested", event="liane")
        feedback = trace.expect(type=("audio_started", "message"))
    if feedback["type"] == "message":
        assert feedback["text"] == message and feedback["speak"], feedback
    else:
        assert feedback["event"] == event, feedback
        trace.expect(type="cue_finished", event=event, sequence=feedback["sequence"])


def edit_commands(hwnd, trace):
    type_text(hwnd, "12abc34")
    boundary(hwnd, trace, 0x24, 0, 7)
    press(hwnd, 0x27)
    press(hwnd, 0x27)
    time.sleep(.2)
    erase(hwnd, trace, "\x13", "erase_left", "Apagado à esquerda.")
    boundary(hwnd, trace, 0x25, 0, 5)
    boundary(hwnd, trace, 0x23, 5, 5)
    press(hwnd, 0x25)
    press(hwnd, 0x25)
    time.sleep(.2)
    erase(hwnd, trace, "\x04", "erase_right", "Apagado à direita.")
    boundary(hwnd, trace, 0x27, 3, 3)
    type_text(hwnd, "\r")
    trace.expect(type="field_updated")
    assert trace.expect(type="reading")["text"] == "Recebi 3 caracteres"
    press(hwnd, 0x26)
    expect_editor(trace, "abc")
    erase(hwnd, trace, "\x19", "erase_line", "Campo apagado.")
    boundary(hwnd, trace, 0x27, 0, 0)
    type_text(hwnd, "\r")
    trace.expect(type="field_updated")
    assert trace.expect(type="reading")["text"] == "Recebi 0 caracteres"
    press(hwnd, 0x26)
    expect_editor(trace, "")


def test_field(engine, address, value, temp):
    log = ROOT / f"pesquisa/edicao-{engine}.jsonl"
    log.unlink(missing_ok=True)
    args = [ROOT / "dist/Webvox/Webvox.exe", "--dados", temp, "--registro", log,
            "--sem-importar-dosvox", "--perfil-sonoro", "normal"]
    if engine == "chrome":
        args.append("--chrome-padrao")
    with isolated_desktop() as desktop:
        child = DesktopProcess(desktop, args, temp)
        try:
            hwnd = wait_for(lambda: next((h for pid in direct_children(child.pid) for h, _, cls in windows(pid)
                                          if cls.casefold() == "dvwincrt"), None), timeout=20)
            trace = Trace(log)
            trace.expect(type="message", text="Menu do Webvox.", speak=False)
            assert not any(e["type"] == "snapshot" for e in trace.events())
            type_text(hwnd, "t")
            trace.expect(type="message", text=lambda text: text.startswith("Endereço HTTP"))
            time.sleep(.15)
            type_text(hwnd, address + "\r")
            trace.expect(type="reading", kind="title", timeout=30)
            type_text(hwnd, "f")
            assert trace.expect(type="reading", kind="form")["text"].strip()
            trace.expect(type="audio", event="tag:normal:FORM")
            type_text(hwnd, "e")
            start = expect_editor(trace, "")
            if engine != "google":
                edit_commands(hwnd, trace)
            boundary(hwnd, trace, 0x25, 0, 0)
            boundary(hwnd, trace, 0x27, 0, 0)
            type_text(hwnd, "x")
            boundary(hwnd, trace, 0x27, 1, 1)
            type_text(hwnd, "\b")
            boundary(hwnd, trace, 0x27, 0, 0)
            # Comece a digitar durante o bipe e confira o valor completo no DOM.
            press(hwnd, 0x25)
            trace.expect(type="audio_started", event="edit_boundary")
            type_text(hwnd, value)
            boundary(hwnd, trace, 0x27, len(value), len(value))
            press(hwnd, 0x0D if engine == "google" else 0x28)
            trace.expect(type="field_updated")
            after = trace.expect(type="reading")
            if engine != "google":
                assert after["text"] == f"Recebi {len(value)} caracteres", after
            press(hwnd, 0x26)
            expect_editor(trace, value)
            boundary(hwnd, trace, 0x24, 0, len(value))
            boundary(hwnd, trace, 0x25, 0, len(value))
            boundary(hwnd, trace, 0x23, len(value), len(value))
            press(hwnd, 0x26)
            trace.expect(type="reading")
            if engine != "google":
                type_text(hwnd, "e")
                trace.expect(type="audio_started", event="tag:normal:INPUT")
                type_text(hwnd, "z")
                trace.expect(type="audio_interrupted", event="tag:normal:INPUT")
                trace.expect(type="edit_start", multiline=False)
                press(hwnd, 0x28)
                trace.expect(type="field_updated")
                trace.expect(type="reading", text=f"Recebi {len(value) + 1} caracteres")
            type_text(hwnd, "q")
            assert child.wait(15) == 0
            assert not any("tecle enter" in e.get("text", "").casefold() for e in trace.events())
            print(engine, "limite HTML", start["limit"], "digitados", len(value), "setas OK", flush=True)
        finally:
            child.close()


if __name__ == "__main__":
    with TemporaryDirectory(dir=ROOT / "pesquisa", ignore_cleanup_errors=True) as folder:
        path = Path(folder) / "busca.html"
        path.write_text("""<!doctype html><meta charset=utf-8><title>Busca</title>
            <form><textarea aria-label="Pesquisar" role="combobox"
            oninput="document.querySelector('p').textContent='Recebi '+this.value.length+' caracteres'"></textarea>
            <p>Vazio</p><button>Enviar</button></form>""", encoding="utf8")
        if "--google" in sys.argv:
            test_field("google", "https://www.google.com/", "Teste de edicao", folder)
        else:
            for engine in ("webview2", "chrome"):
                test_field(engine, path.as_uri(), "abc" * 101, folder)
