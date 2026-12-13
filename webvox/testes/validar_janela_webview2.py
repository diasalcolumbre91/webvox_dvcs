"""Verifica os HWND do portátil e a leitura no WebView2 em um desktop isolado."""

from ctypes import byref, wintypes
from pathlib import Path
from tempfile import TemporaryDirectory

from desktop_gui import direct_children
from validar_executavel import ROOT, browser_fixture
from windows_gui import USER, press, send_extended_key, wait_for, windows


USER.IsWindowVisible.argtypes = (wintypes.HWND,)


def webview_process(reader):
    python = wintypes.DWORD()
    USER.GetWindowThreadProcessId(reader, byref(python))
    return next(pid for pid in direct_children(python.value)
                if any(title == "Google no Webvox" for _, title, _ in windows(pid)))


def host_window(pid):
    return next((handle for handle, title, _ in windows(pid) if title == "Google no Webvox"), None)


def assert_hidden(pid):
    assert host_window(pid), "O conector perdeu a janela"
    visible = [(title, name) for handle, title, name in windows(pid) if USER.IsWindowVisible(handle)]
    assert not visible, visible


def exercise_hidden_window(folder, data, log):
    with browser_fixture(folder, data, log, "elos?janela", profile="resumido") as (reader, trace, server):
        trace.expect(type="audio", event="start", file="som/Webvox/Wbinic.wav")
        trace.expect(type="message", text="Webvox 7.0", speak=False)
        trace.expect(type="version_speech", text="sete ponto zero", backend="DVCS")
        trace.expect(type="reading", text="Índice de notícias de teste")
        pid = webview_process(reader)
        handle = host_window(pid)
        assert_hidden(pid)
        wait_for(lambda: server.window_states)
        # A leitura precisa avançar sozinha, mesmo com a tecla repetida durante o título.
        start = trace.cursor
        for _ in range(4):
            press(reader, 0x7A)
        following = trace.expect(type=("reading", "reading_interrupted", "browser_visible", "key"))
        assert following["type"] == "reading" and following["text"] == "Notícia 1", following
        assert not any(e["type"] in {"reading_interrupted", "speech_stop", "key"}
                       for e in trace.events()[start:trace.cursor])
        for index, code in enumerate((None, 0x45, 0x85), 2):
            press(reader, 0x27)
            link = trace.expect(type="reading", text=f"Notícia {index}")
            if code is None:
                press(reader, 0x7A)
            else:
                send_extended_key(reader, code)
                trace.expect(type="key", key=f"00{code:02x}")
            press(reader, 0x25)
            trace.expect(type="reading", item=link["item"], text=link["text"])
            assert host_window(pid) == handle
            assert_hidden(pid)
        press(reader, 0x7B)  # F12 continua abrindo o catálogo.
        trace.expect(type="message", text=lambda t: t.startswith("1 de 246."))
        press(reader, 0x1B)
        press(reader, 0x0D)
        trace.expect(type="reading", text="Resultado de busca do ensaio")
        assert server.query == ["4"]
        assert_hidden(pid)
        press(reader, 0x28)
        trace.expect(type="reading", text="Termo recebido no servidor local.")
        assert server.window_states == ["visible-false"], server.window_states
        assert not any(e["type"] == "browser_visible" or "Janela do navegador" in e.get("text", "")
                       for e in trace.events())
        print("F11 ignorada na leitura contínua e nos elos. F12 abriu o catálogo. "
              "WebView2 oculto, página sem foco e quarto elo aberto na mesma sessão.")


if __name__ == "__main__":
    with TemporaryDirectory(dir=ROOT / "pesquisa", ignore_cleanup_errors=True) as directory:
        exercise_hidden_window(ROOT / "dist/Webvox", Path(directory), ROOT / "pesquisa/janela-webview2.jsonl")
