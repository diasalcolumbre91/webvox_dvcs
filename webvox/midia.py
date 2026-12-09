"""Controles de áudio e vídeo da página ativa acionados pelo teclado."""

from collections import deque
from pathlib import Path

from sessao import location
from transporte import BrowserError


MEDIA_KEYS = {
    b"k": ("toggle", 0), b"j": ("seek", -10), b".": ("seek", 10),
    b"-": ("volume", -10), b"+": ("volume", 10), b"u": ("mute", 0),
    b"z": ("autoplay", 0),
}
MESSAGES = {
    "missing": "Não encontrei um player de áudio ou vídeo nesta página.",
    "stale": "A página mudou antes do comando de mídia.",
    "paused": "Reprodução pausada.",
    "playing": "Reproduzindo.",
    "play_error": "O navegador não conseguiu iniciar a reprodução.",
    "buffering": "Aguardando o carregamento do áudio ou vídeo.",
    "seek_unavailable": "Ainda não é possível mudar a posição da reprodução.",
    "autoplay_enabled": "Reprodução automática ligada.",
    "autoplay_disabled": "Reprodução automática desligada.",
    "autoplay_unavailable": "O player não informou a opção de reprodução automática.",
}


class MediaCommands:
    def __init__(self, ui, session):
        self.ui = ui
        self.session = session
        self.requests = deque()
        self.pending = None
        root = Path(getattr(__loader__, "archive", __file__)).resolve().parent
        self.script = (root / "midia.js").read_text(encoding="utf-8")

    def request(self, action, step):
        page = self.session.cursor.page
        if self.session.navigation is not None or page is None:
            self.ui.write("Aguarde a abertura da página para controlar a mídia.")
            return
        self.requests.append((location(page), page["url"], action, step))
        if self.pending is None:
            self._submit()

    def _submit(self):
        page = self.session.cursor.page
        current = location(page) if page and self.session.navigation is None else None
        while self.requests:
            expected, address, action, step = self.requests.popleft()
            if expected == current:
                task = self.session.worker.submit(self.session.browser.media_action,
                                                  self.script, expected[0], address, action, step)
                self.pending = expected, task
                return

    def poll(self):
        if self.pending is None or not self.pending[1].done():
            return
        expected, task = self.pending
        self.pending = None
        page = self.session.cursor.page
        if page and self.session.navigation is None and location(page) == expected:
            try:
                result = task.result()
            except BrowserError as error:
                self.ui.write(f"Controle de mídia: {error}")
            else:
                self.report(result)
        self._submit()

    def report(self, result):
        status = result.get("status") if isinstance(result, dict) else None
        if status == "position":
            minutes, seconds = divmod(result["position"], 60)
            text = f"Posição {minutes:02d}:{seconds:02d}."
        elif status == "volume":
            text = f"Volume {result['volume']} por cento."
            if result["muted"]:
                text += " Som desligado."
        elif status == "mute":
            text = "Som desligado." if result["muted"] else "Som ligado."
        else:
            text = MESSAGES.get(status, "O navegador não informou o estado da mídia.")
        self.ui.write(text)
