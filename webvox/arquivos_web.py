"""Recepção de arquivos pelos navegadores e encaminhamento para leitores do Dosvox."""

from dataclasses import dataclass
from mimetypes import guess_extension, guess_type
import os
from pathlib import Path, PureWindowsPath
from queue import Empty, SimpleQueue
from shutil import copyfileobj
import subprocess
from tempfile import mkdtemp
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname
from uuid import UUID, uuid4

from carregamento import PageTransfer
from exportacao import staged_output
from transporte import BrowserError


PAGE_TYPES = {"text/html", "application/xhtml+xml", "application/xhtml", "application/xml", "text/xml"}
MIME_ALIASES = {
    "audio/wav": ("audio/wave", "audio/x-wav"),
    "audio/midi": ("audio/mid", "audio/x-midi"),
    "audio/x-midi": ("audio/mid", "audio/midi"),
    "audio/x-ms-wma": ("audio/wma",),
    "video/x-msvideo": ("video/msvideo",),
}


def media_type(value):
    return value.partition(";")[0].strip().lower()


def file_name(value, mime):
    name = PureWindowsPath(value).name
    name = "".join("_" if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in name).strip(" .")
    if not name or os.path.isreserved(name):
        name = "arquivo"
    if not Path(name).suffix:
        name += guess_extension(mime) or ".bin"
    return name


@dataclass(frozen=True)
class WebFile:
    name: str
    mime: str
    path: Path | None
    temporary: bool = False


class FileTransfer(PageTransfer):
    def __init__(self, guid, name):
        super().__init__("", True)
        self.guid = guid
        self.name = name
        self.finished = False

    def progress(self, guid, received, total):
        if self.guid == guid:
            self.counts = received, total if total and total > 0 else None


class DownloadInbox:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.ready = SimpleQueue()
        self.current = None

    def finish(self, guid):
        if self.current and self.current.guid == guid:
            self.current.finished = True
            self.current = None

    def received_file(self, name, mime, guid):
        return WebFile(file_name(name, mime), mime, self.directory / str(UUID(guid)), True)


class ChromeDownloads(DownloadInbox):
    """Traduz os avisos do Chrome em arquivos prontos para a janela DVCS."""

    def __init__(self, directory):
        super().__init__(directory)
        self.receiving = {}
        self.content_types = {}

    def collect(self, events):
        began = False
        for event in events:
            match event:
                case ("Network.responseReceived", url, declared):
                    mime = media_type(declared)
                    if mime not in PAGE_TYPES:
                        if len(self.content_types) >= 256:
                            self.content_types.pop(next(iter(self.content_types)))
                        self.content_types[url] = mime
                case ("Page.downloadWillBegin", url, guid, suggested):
                    mime = self.content_types.get(url) or guess_type(suggested)[0] or "application/octet-stream"
                    self.receiving[guid] = self.received_file(suggested, mime, guid)
                    if self.current is None:
                        self.current = FileTransfer(guid, self.receiving[guid].name)
                    began = True
                case ("Page.downloadProgress", guid, "inProgress", received, total):
                    if self.current:
                        self.current.progress(guid, received, total)
                case ("Page.downloadProgress", guid, state):
                    self.finish(guid)
                    transfer = self.receiving.pop(guid, None)
                    if transfer is not None:
                        self.ready.put(transfer if state == "completed" else WebFile(transfer.name, transfer.mime, None))
        return began


class WebViewDownloads(DownloadInbox):
    """Recebe os avisos de transferência emitidos pelo host WebView2."""

    def collect(self, events):
        began = False
        for event in events:
            state = event["state"]
            if state == "started":
                if self.current is None:
                    self.current = FileTransfer(event["id"], file_name(event["name"] or "", event["mime"] or ""))
                began = True
            elif state == "progress" and self.current:
                self.current.progress(event["id"], event["received"], event["total"])
            elif state in {"completed", "interrupted"}:
                self.finish(event["id"])
                suggested = event["name"] or ""
                mime = media_type(event["mime"] or "") or guess_type(suggested)[0] or "application/octet-stream"
                if state == "completed":
                    try:
                        transfer = self.received_file(suggested, mime, event["id"])
                    except (ValueError, TypeError, AttributeError) as error:
                        raise BrowserError("O WebView2 enviou um identificador de arquivo inválido.",
                                           "invalid response") from error
                else:
                    transfer = WebFile(file_name(suggested, mime), mime, None)
                self.ready.put(transfer)
        return began


class WebFileActions:
    def __init__(self, ui, presentation, inbox, downloads, documents, start=subprocess.Popen):
        self.ui = ui
        self.presentation = presentation
        self.inbox = inbox
        self.downloads = downloads
        self.documents = documents
        self.start = start
        self.inline = []

    def reader(self, mime):
        for key in (mime, *MIME_ALIASES.get(mime, ())):
            value = self.ui.dvcs.sintAmbiente("WEBVOX", key).strip().strip('"')
            if value:
                return os.path.expandvars(value)
        return ""

    def offer_page(self, page, session):
        mime = media_type(page.get("mime", ""))
        if not mime or mime in PAGE_TYPES or (mime.startswith("text/") and not self.reader(mime)):
            return False
        url = page["url"]
        parts = urlsplit(url)
        name = file_name(unquote(parts.path.rsplit("/", 1)[-1]), mime)
        self.ui.write(f"Arquivo {name}.")
        if self.ui.waiting():
            return True
        if parts.scheme == "file":
            self.offer(WebFile(name, mime, Path(url2pathname(url, require_scheme=True))))
        else:
            path = self.inbox.directory / ("pagina-" + uuid4().hex)
            ticket = session.worker.submit(self.receive, session.browser, url, path)
            self.inline.append((ticket, WebFile(name, mime, path, True)))
        return True

    @staticmethod
    def receive(browser, url, path):
        path.write_bytes(browser.original_source(expected_url=url))

    def poll(self):
        if self.inline and self.inline[0][0].done():
            ticket, item = self.inline.pop(0)
            try:
                ticket.result()
            except (BrowserError, OSError) as error:
                self.presentation.notice("source_unavailable", f"Arquivo indisponível. {error}")
            else:
                self.offer(item)
            return
        try:
            item = self.inbox.ready.get_nowait()
        except Empty:
            return
        self.offer(item)

    def offer(self, item):
        try:
            if item.path is None or not item.path.is_file():
                self.presentation.notice("ftp_interrupted", f"Recepção de {item.name} interrompida.")
                return
            reader = self.reader(item.mime)
            choices = ["Abrir com o leitor do Dosvox", "Salvar arquivo"] if reader else ["Salvar arquivo"]
            choice = self.ui.choose(f"Arquivo disponível. {item.name}", choices)
            if choice is None:
                return
            if reader and choice == 0:
                self.open_reader(item, reader)
            else:
                self.save(item)
        except OSError as error:
            self.presentation.notice("write_error", f"Não foi possível receber {item.name}. {error}")
        finally:
            if item.temporary:
                try:
                    item.path.unlink(missing_ok=True)
                except OSError:
                    # A pasta temporária será removida após o encerramento do navegador.
                    pass

    def open_reader(self, item, reader):
        path = item.path
        if item.temporary:
            self.documents.mkdir(parents=True, exist_ok=True)
            path = Path(mkdtemp(prefix="leitura-", dir=self.documents)) / item.name
            self.copy(item.path, path)
        try:
            self.start([reader, str(path)])
        except OSError:
            self.presentation.notice("reader_error", "Não foi possível executar o leitor.")
            self.ui.write(f"Arquivo em {path}.")
        else:
            self.presentation.notice("external_open", f"Documento aberto. {path}.")

    def save(self, item):
        self.presentation.player.notice("save_original")
        answer = self.ui.edit("Informe onde salvar o arquivo.", str(self.downloads / item.name))
        if not answer or not answer.strip():
            return
        target = Path(answer.strip()).expanduser()
        present = target.exists()
        if present and not self.ui.confirm(f"Substituir {target}?"):
            return
        self.copy(item.path, target, replace=present)
        self.presentation.notice("ok", f"Arquivo gravado em {target}.")

    @staticmethod
    def copy(source, target, replace=False):
        target.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as incoming, staged_output(target, replace=replace) as outgoing:
            copyfileobj(incoming, outgoing)
