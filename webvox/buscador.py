"""Menu B do legado. Recebe e grava as páginas listadas no Buscador.ini."""

from datetime import date
import os
from pathlib import Path

from controles import page_address
from exportacao import reading_text, write_page
from transporte import BrowserError


WEEKDAYS = ("SEGUNDA", "TERCA", "QUARTA", "QUINTA", "SEXTA", "SABADO", "DOMINGO")


def scheduled_pages(path, day):
    for line in path.read_text(encoding="cp1252").splitlines():
        line = line.strip()
        if not line or line.startswith((";", "#")):
            continue
        if line.startswith("["):
            weekday, _, line = line[1:].partition("]")
            weekday = weekday.upper().translate(str.maketrans("ÇÁ", "CA"))
            if weekday != WEEKDAYS[day]:
                continue
            line = line.lstrip()
        if line.startswith('"'):
            address, _, name = line[1:].partition('"')
            name = name.strip().removeprefix("=").strip()
        else:
            address, _, name = line.partition("=")
        if address.strip() and name.strip():
            yield address.strip(), name.strip()


class BatchPages:
    def __init__(self, ui, presentation, worker, browser, source, destination):
        self.ui = ui
        self.presentation = presentation
        self.worker = worker
        self.browser = browser
        self.source = source
        self.destination = destination
        self.request = None

    def __call__(self):
        if self.request is not None:
            self.ui.write("O Buscador já está recebendo páginas.")
            return
        try:
            pages = list(scheduled_pages(self.source, date.today().weekday()))
        except (OSError, UnicodeError):
            self.presentation.notice("batch_missing", "Não consegui ler o arquivo de endereços do Buscador.")
            return
        if not pages:
            self.ui.write("O Buscador não tem páginas previstas para hoje.")
            return
        self.presentation.player.notice("batch_format")
        choice = self.ui.choose("Formato das páginas do Buscador", ["Original", "Texto"],
                                shortcuts={b"o": "original", b"t": "text"})
        if choice is None:
            return
        original = choice[0] == "original" if isinstance(choice, tuple) else choice == 0
        references = False
        if not original:
            self.presentation.player.notice("ask_references")
            references = self.ui.confirm("Incluir os endereços dos elos?")
        self.request = self.worker.submit(self.receive, pages, original, references)
        self.presentation.notice("batch_loading", "O Buscador está gravando as páginas.", interruptible=True)

    def receive(self, pages, original, references):
        saved = []
        failed = []
        self.destination.mkdir(parents=True, exist_ok=True)
        with self.browser() as browser:
            for address, name in pages:
                try:
                    if Path(name).name != name or os.path.isreserved(name) or name in {".", ".."}:
                        raise ValueError("Nome de arquivo inválido.")
                    filename = (name if Path(name).suffix else name + ".htm") if original else name + ".txt"
                    browser.navigate(page_address(address))
                    page = browser.snapshot()
                    if (page.get("status") or 0) >= 400:
                        failed.append(name)
                        continue
                    data = browser.original_source() if original else reading_text(page, references).encode("utf-8-sig")
                    write_page(self.destination / filename, data, replace=False)
                    saved.append(filename)
                except (OSError, ValueError, BrowserError):
                    failed.append(name)
        return saved, failed

    def poll(self):
        if self.request is None or not self.request.done():
            return
        request, self.request = self.request, None
        try:
            saved, failed = request.result()
        except (OSError, BrowserError) as error:
            self.ui.write(f"O Buscador não conseguiu gravar as páginas. {error}")
            return
        if saved:
            self.presentation.notice("batch_first_saved", "Primeira página gravada.", interruptible=True)
            self.ui.write(saved[0])
            if not failed:
                self.presentation.notice("batch_complete", "O Buscador concluiu a gravação.", interruptible=True)
        else:
            self.presentation.notice("batch_nothing_saved", "O Buscador não gravou páginas.", interruptible=True)
        self.ui.write(f"Buscador. {len(saved)} páginas gravadas em {self.destination}.")
        if failed:
            self.ui.write("Páginas que não foram gravadas. " + ", ".join(failed) + ".")
