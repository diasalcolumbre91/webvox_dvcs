"""Percursos de edição e sinais dos campos no executável com DVCS."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from validar_carga_e_editor import application, expect_typing_cues, open_address
from validar_teclado import ROOT, expect_field_line
from windows_gui import USER, go_to_page_start, press, type_text


PAGE = """<!doctype html><meta charset=utf-8><title>Atalhos de edição</title>
<input aria-label="Nome" value="Ana Maria">
<div contenteditable="true" aria-multiline="false" role="textbox" aria-label="Assunto">Teste</div>
<div contenteditable="true" aria-multiline="true" role="textbox" aria-label="Recado"><p>Um dois</p><p>Remover</p><p>Fim</p></div>
<button>Fim do teste</button>"""


def extended(hwnd, code):
    # Código estendido do DVCRT sem alterar as teclas físicas do usuário.
    for byte in (0, code):
        assert USER.PostMessageA(hwnd, 0x102, byte, 1)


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
    extended(hwnd, 0x5E)
    expect_field_line(trace, text)
    type_text(hwnd, "\x0b")
    trace.expect(type="field_feedback", action="column", position=first)
    press(hwnd, 0x70)
    trace.expect(type="field_feedback", action="word", position=len(text))
    extended(hwnd, 0x73)
    trace.expect(type="field_feedback", action="word_move", position=second)
    extended(hwnd, 0x74)
    trace.expect(type="field_feedback", action="word_move", position=len(text))


def test_shortcuts(folder, engine, profile, url):
    with application(folder, engine, "atalhos-" + profile, profile) as (hwnd, trace):
        open_address(hwnd, trace, url)
        trace.expect(type="reading", kind="title", timeout=30)
        go_to_page_start(hwnd)
        trace.expect(type="reading", kind="title")
        field(hwnd, trace, profile, "Nome", "Ana Maria", False)
        review(hwnd, trace, "Ana Maria", 3, 4)
        type_text(hwnd, "\x7f")
        extended(hwnd, 0x5E)
        expect_field_line(trace, "Ana ")
        type_text(hwnd, "\x15")
        for _ in range(3):
            trace.expect(type="cue_finished", event="edit_boundary")
        type_text(hwnd, "!")
        extended(hwnd, 0x5E)
        expect_field_line(trace, "!Ana Maria")
        type_text(hwnd, "\x1b")
        trace.expect(type="edit_end", key="1b")
        field(hwnd, trace, profile, "Assunto", "Teste", False)
        extended(hwnd, 0x5E)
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
        type_text(hwnd, "Nova")
        extended(hwnd, 0x5E)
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
        print(engine, profile, "Sinais de campo, F1, Ctrl+F1, Ctrl+K, palavras, Ctrl+Backspace, Ctrl+U e F7 OK.", flush=True)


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
