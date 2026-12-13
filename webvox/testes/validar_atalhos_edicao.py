"""Percursos de edição e sinais dos campos no executável com DVCS."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from validar_carga_e_editor import application, expect_typing_cues
from validar_teclado import ROOT, expect_field_line
from windows_gui import go_to_page_start, press, send_extended_key, type_text


PAGE = """<!doctype html><meta charset=utf-8><title>Atalhos de edição</title>
<input aria-label="Nome" value="Ana Maria">
<div contenteditable="true" aria-multiline="false" role="textbox" aria-label="Assunto">Teste</div>
<div contenteditable="true" aria-multiline="true" role="textbox" aria-label="Recado"><p>Um dois</p><p>Remover</p><p>Fim</p></div>
<button>Fim do teste</button>"""


def open_with_stray_key(hwnd, trace, address):
    press(hwnd, 0x7A)
    type_text(hwnd, "t")
    trace.expect(type="address_ready")
    middle = len(address) // 2
    type_text(hwnd, address[:middle])
    press(hwnd, 0x7A)
    type_text(hwnd, address[middle:] + "\r")
    trace.expect(type="reading", kind="title", text="Atalhos de edição", timeout=30)


def field(hwnd, trace, profile, title, value, multiline):
    type_text(hwnd, "e")
    trace.expect(type="reading", kind="edit", text=title)
    start = trace.cursor
    expected = 0
    if profile == "normal":
        expected = 2 if multiline else 1
        expect_typing_cues(trace, expected)
    elif multiline:
        title += ". Campo de edição. Tecle Enter para editar"
    else:
        title += ". Campo de edição"
    trace.expect(type="message", text=title + ". " + value + ".", speak=True)
    start_events = trace.events()[start:trace.cursor]
    assert sum(e.get("event") == "tag:normal:INPUT" and e["type"] == "audio_started"
               for e in start_events) == expected
    if multiline:
        time.sleep(.15)
        assert not any(e["type"] == "edit_start" for e in trace.events()[start:])
        press(hwnd, 0x0D)
    trace.expect(type="edit_start", multiline=multiline)


def review(hwnd, trace, text, first, second):
    press(hwnd, 0x24)
    trace.expect(type="cue_finished", event="edit_boundary")
    press(hwnd, 0x70)
    trace.expect(type="field_feedback", action="word", position=first)
    send_extended_key(hwnd, 0x5E)
    expect_field_line(trace, text)
    type_text(hwnd, "\x0b")
    trace.expect(type="field_feedback", action="column", position=first)
    press(hwnd, 0x70)
    trace.expect(type="field_feedback", action="word", position=len(text))
    send_extended_key(hwnd, 0x73)
    trace.expect(type="field_feedback", action="word_move", position=second)
    send_extended_key(hwnd, 0x74)
    trace.expect(type="field_feedback", action="word_move", position=len(text))


def test_shortcuts(folder, engine, profile, url):
    with application(folder, engine, "atalhos-" + profile, profile) as (hwnd, trace):
        open_with_stray_key(hwnd, trace, url)
        press(hwnd, 0x7A)
        go_to_page_start(hwnd)
        trace.expect(type="reading", kind="title")
        field(hwnd, trace, profile, "Nome", "Ana Maria", False)
        press(hwnd, 0x7A)
        review(hwnd, trace, "Ana Maria", 3, 4)
        type_text(hwnd, "\x7f")
        send_extended_key(hwnd, 0x5E)
        expect_field_line(trace, "Ana ")
        type_text(hwnd, "\x15")
        for _ in range(3):
            trace.expect(type="cue_finished", event="edit_boundary")
        type_text(hwnd, "!")
        send_extended_key(hwnd, 0x5E)
        expect_field_line(trace, "!Ana Maria")
        type_text(hwnd, "\x1b")
        trace.expect(type="edit_end", key="1b")
        field(hwnd, trace, profile, "Assunto", "Teste", False)
        send_extended_key(hwnd, 0x68)
        trace.expect(type="message", text=lambda t: "bateria" in t.casefold() or t == "Carga desconhecida.")
        send_extended_key(hwnd, 0x5E)
        expect_field_line(trace, "Teste")
        type_text(hwnd, "\x1b")
        trace.expect(type="edit_end", key="1b")
        field(hwnd, trace, profile, "Recado", "Um dois\nRemover\nFim", True)
        expect_field_line(trace, "Um dois")
        review(hwnd, trace, "Um dois", 2, 3)
        press(hwnd, 0x28)
        expect_field_line(trace, "Remover")
        press(hwnd, 0x76)
        trace.expect(type="audio", event="line_removed")
        expect_field_line(trace, "Fim")
        press(hwnd, 0x26)
        expect_field_line(trace, "Um dois")
        press(hwnd, 0x0D)
        expect_field_line(trace)
        type_text(hwnd, "No")
        press(hwnd, 0x7A)
        type_text(hwnd, "va")
        send_extended_key(hwnd, 0x5E)
        expect_field_line(trace, "Nova")
        type_text(hwnd, "\x1b")
        trace.expect(type="field_updated")
        trace.expect(type="audio", event="ok")
        time.sleep(.6)
        press(hwnd, 0x0D)
        trace.expect(type="edit_start", multiline=True)
        expect_field_line(trace, "Um dois")
        for line in ("Nova", "Fim"):
            press(hwnd, 0x28)
            expect_field_line(trace, line)
        type_text(hwnd, "\x1b")
        trace.expect(type="edit_end", key="1b")
        assert sum(e["type"] == "field_updated" for e in trace.events()) == 1
        assert not any(e["type"] == "browser_visible" or e.get("key") in {"0045", "0085"} for e in trace.events())
        print(engine, profile, "F11 ignorada no menu, endereço, leitura e campos. "
              "Ctrl+F11, sinais, F1, Ctrl+F1, Ctrl+K, palavras, Ctrl+Backspace, Ctrl+U e F7 OK.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--portatil", type=Path, default=ROOT / "dist/Webvox")
    parser.add_argument("--motor", choices=["chrome", "webview2"])
    parser.add_argument("--perfil", choices=["normal", "detalhado"])
    args = parser.parse_args()
    with TemporaryDirectory(dir=ROOT / "pesquisa") as tmp:
        page = Path(tmp) / "atalhos.html"
        page.write_text(PAGE, encoding="utf8")
        for engine in ([args.motor] if args.motor else ["webview2", "chrome"]):
            for profile in ([args.perfil] if args.perfil else ["normal", "detalhado"]):
                test_shortcuts(args.portatil.resolve(), engine, profile, page.as_uri())
