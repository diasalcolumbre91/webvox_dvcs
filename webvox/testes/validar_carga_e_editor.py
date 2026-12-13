"""Exercita carga HTTP retida e editor multilinha com o portátil em uma área de trabalho isolada."""

import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time

from desktop_gui import DesktopProcess, direct_children, isolated_desktop
from validar_teclado import ROOT, Trace, expect_field_line
from windows_gui import go_to_page_start, press, type_text, wait_for, windows


@contextmanager
def application(folder, engine, test, profile="normal", *, prepare=None):
    log = ROOT / f"pesquisa/{test}-{engine}.jsonl"
    log.unlink(missing_ok=True)
    with TemporaryDirectory(dir=ROOT / "pesquisa", ignore_cleanup_errors=True) as temp, isolated_desktop() as desktop:
        if prepare:
            prepare(Path(temp))
        args = [folder / "Webvox.exe", "--dados", temp, "--registro", log,
                "--sem-importar-dosvox", "--perfil-sonoro", profile]
        if engine == "chrome":
            args.append("--chrome-padrao")
        child = DesktopProcess(desktop, args, temp)
        try:
            hwnd = wait_for(lambda: next((h for pid in direct_children(child.pid) for h, _, cls in windows(pid)
                                          if cls.casefold() == "dvwincrt"), None), timeout=25)
            trace = Trace(log)
            trace.expect(type="message", text="Menu do Webvox.")
            yield hwnd, trace
            type_text(hwnd, "q")
            assert child.wait(15) == 0
            assert not any(e["type"] == "audio_error" for e in trace.events())
        finally:
            child.close()


def open_address(hwnd, trace, address):
    type_text(hwnd, "t")
    trace.expect(type="address_ready")
    type_text(hwnd, address + "\r")


class SlowPage(BaseHTTPRequestHandler):
    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, ConnectionAbortedError):
            pass  # O navegador pode encerrar a conexão antes mesmo do GET.

    def do_GET(self):
        if self.path == "/favicon.ico":
            self.send_error(404)
            return
        if self.path in {"/pagina", "/arquivo"}:
            self.server.waiting.set()
            self.server.headers_ready.wait(12)
        self.send_response(200)
        if self.path in {"/arquivo", "/interromper"}:
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", "attachment; filename=exemplo.bin")
        else:
            self.send_header("Content-Type", "text/html")
        if self.path != "/sem-tamanho":
            self.send_header("Content-Length", "32768")
        self.end_headers()
        try:
            self.wfile.write(b"<title>Teste de progresso</title><body>".ljust(8192))
            self.wfile.flush()
            self.server.first.set()
            self.server.advance.wait(12)
            self.wfile.write(b" " * 8192)
            self.wfile.flush()
            self.server.second.set()
            self.server.release.wait(12)
            self.wfile.write(b"<p>Chegou</p>".ljust(16384))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def log_message(self, *args):
        pass


def click(trace):
    cue = trace.expect(type="audio_started", event="loading_click", timeout=5)
    trace.expect(type="audio_device", sequence=cue["sequence"], accepted=True)
    return cue


def progress(hwnd, trace, key, expected):
    type_text(hwnd, key)
    event = trace.expect(type="message", timeout=4)
    assert event["text"] == expected and event["speak"], event


def test_load(folder, engine, attachments=False):
    test = "arquivo" if attachments else "carga"
    with ThreadingHTTPServer(("127.0.0.1", 0), SlowPage) as server, application(folder, engine, test) as (hwnd, trace):
        server.waiting, server.headers_ready = Event(), Event()
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            pages = ("arquivo", "interromper") if attachments else ("cancelar", "pagina", "sem-tamanho")
            for page in pages:
                server.advance, server.release = Event(), Event()
                server.first, server.second = Event(), Event()
                open_address(hwnd, trace, f"http://127.0.0.1:{server.server_port}/{page}")
                if page in {"pagina", "arquivo"}:
                    assert server.waiting.wait(4)
                    click(trace)
                    progress(hwnd, trace, "\b", "0 por cento.")
                    if attachments:
                        type_text(hwnd, " ")
                        muted = trace.expect(type="cue_finished", event="loading_beep")
                    server.headers_ready.set()
                assert server.first.wait(4)
                if attachments:
                    trace.expect(type="download_started")
                    time.sleep(1.2)
                    if page == "arquivo":
                        assert not any(e.get("event") == "loading_click" and e["time"] >= muted["time"] for e in trace.events())
                        progress(hwnd, trace, "\b", "25 por cento de 32768 bytes. exemplo.bin")
                        server.advance.set()
                        assert server.second.wait(2)
                        time.sleep(1.2)
                        progress(hwnd, trace, "x", "50 por cento de 32768 bytes. exemplo.bin")
                        type_text(hwnd, " ")
                        trace.expect(type="cue_finished", event="loading_beep")
                        click(trace)
                        server.release.set()
                        saved = trace.expect(type="message", text="1 de 1. Salvar arquivo")
                        assert not any(e.get("event") == "menu_choice" and muted["time"] <= e["time"] < saved["time"]
                                       for e in trace.events())
                        type_text(hwnd, "\x1b")
                        trace.expect(type="key", key="1b")
                    else:
                        click(trace)
                        type_text(hwnd, "\x1b")
                        trace.expect(type="message", text="Cancelar o carregamento? S confirma e N continua.")
                        type_text(hwnd, "s")
                        trace.expect(type="audio", event="ftp_interrupted", timeout=5)
                    continue
                click(trace)
                if page == "sem-tamanho":
                    progress(hwnd, trace, "\b", "8192 bytes")
                else:
                    progress(hwnd, trace, "\b", f"25 por cento de 32768 bytes. {page}")
                if page != "sem-tamanho":
                    type_text(hwnd, "\x1b")
                    trace.expect(type="message", text="Cancelar o carregamento? S confirma e N continua.")
                    type_text(hwnd, "s" if page == "cancelar" else "n")
                    if page == "cancelar":
                        trace.expect(type="audio", event="ftp_interrupted", timeout=5)
                        trace.expect(type="message", text="Menu do Webvox.", timeout=5)
                        server.advance.set()
                        server.release.set()
                        server.second.wait(.2)
                        continue
                type_text(hwnd, " ")
                muted = trace.expect(type="cue_finished", event="loading_beep")
                server.advance.set()
                assert server.second.wait(2)
                time.sleep(1)
                assert not any(e.get("event") == "loading_click" and e["time"] >= muted["time"] for e in trace.events())
                expected = "16384 bytes" if page == "sem-tamanho" else "50 por cento de 32768 bytes. pagina"
                for key in ("t", "l", "\r", "\b"):
                    progress(hwnd, trace, key, expected)
                press(hwnd, 0x28)
                trace.expect(type="message", text=expected, speak=True)
                type_text(hwnd, " ")
                trace.expect(type="cue_finished", event="loading_beep")
                click(trace)
                server.release.set()
                arrived = trace.expect(type="reading", kind="title", text="Teste de progresso")
                time.sleep(.45)
                assert not any(e.get("event") == "loading_click" and e["time"] >= arrived["time"] for e in trace.events())
                type_text(hwnd, "\x1b")
                trace.expect(type="message", text="Menu do Webvox.")
            print(engine, "Anexo, 25%, 50%, silêncio entre etapas, retomada e cancelamento OK." if attachments else
                  "Cancelamento, 0%, 25%, 50%, teclas, cliques, silêncio e tamanho desconhecido OK.", flush=True)
        finally:
            server.headers_ready.set()
            server.advance.set()
            server.release.set()
            server.shutdown()
            worker.join()


def expect_typing_cues(trace, count):
    for _ in range(count):
        started = trace.expect(type="audio_started", event="tag:normal:INPUT", file="som/Somtags/Digitar.wav")
        trace.expect(type="audio_device", accepted=True, sequence=started["sequence"])
        trace.expect(type="cue_finished", event="tag:normal:INPUT", sequence=started["sequence"])


def test_editor(folder, engine, live):
    with application(folder, engine, "gemini" if live else "editor-local") as (hwnd, trace):
        address = "https://bard.google.com/" if live else (ROOT / "testes/paginas/editores.html").as_uri()
        open_address(hwnd, trace, address)
        title = trace.expect(type="reading", kind="title", timeout=30)
        if live:
            time.sleep(4)
        go_to_page_start(hwnd)
        trace.expect(type="reading", kind="title")
        type_text(hwnd, "e")
        field = trace.expect(type="reading", kind="edit")
        expect_typing_cues(trace, 2)
        trace.expect(type="message", text=field["text"], speak=True)
        assert not any(e["type"] == "edit_start" for e in trace.events())
        if live:
            type_text(hwnd, "e")
            trace.expect(type="message", text="Nenhum outro campo de edição nesta direção.")
        type_text(hwnd, "\r")
        trace.expect(type="edit_start", multiline=True)
        expect_field_line(trace)
        for text in ("Primeira", "Segunda", ""):
            type_text(hwnd, text + "\r")
            expect_field_line(trace)
        type_text(hwnd, "Quarta\x1b")
        trace.expect(type="field_updated")
        trace.expect(type="audio", event="ok")
        time.sleep(.8)
        type_text(hwnd, "\r")
        trace.expect(type="edit_start", multiline=True)
        expect_field_line(trace, "Primeira")
        for text in ("Segunda", "", "Quarta"):
            press(hwnd, 0x28)
            expect_field_line(trace, text)
        press(hwnd, 0x26)
        expect_field_line(trace)
        press(hwnd, 0x28)
        expect_field_line(trace, "Quarta")
        type_text(hwnd, " linha\x1b")
        trace.expect(type="field_updated")
        trace.expect(type="audio", event="ok")
        time.sleep(.8)
        go_to_page_start(hwnd)
        trace.expect(type="reading", kind="title")
        type_text(hwnd, "e")
        trace.expect(type="reading", kind="edit", text=field["text"])
        trace.expect(type="message", text=lambda t: "Primeira\nSegunda\n\nQuarta linha" in t)
        if not live:
            type_text(hwnd, "e")
            trace.expect(type="reading", kind="edit", text="Notas")
            trace.expect(type="message", text=lambda t: "Uma\n\nOutra" in t)
        for _ in range(10):
            type_text(hwnd, "b")
            control = trace.expect(type="reading", kind="button")
            if control["text"] in ("Enviar mensagem", "Send message", "Send"):
                break
        else:
            raise AssertionError("O editor não habilitou o botão de envio.")
        assert not any(e.get("event") == "form_submitting" for e in trace.events())
        print(engine, title["text"], field["text"], "4 linhas salvas e relidas, botão localizado sem envio.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--portatil", type=Path, default=ROOT / "dist/Webvox")
    parser.add_argument("--motor", choices=["chrome", "webview2"])
    parser.add_argument("test", choices=["carga", "arquivo", "editor", "gemini"])
    args = parser.parse_args()
    for engine in ([args.motor] if args.motor else ["webview2", "chrome"]):
        if args.test in {"carga", "arquivo"}:
            test_load(args.portatil.resolve(), engine, args.test == "arquivo")
        else:
            test_editor(args.portatil.resolve(), engine, args.test == "gemini")
