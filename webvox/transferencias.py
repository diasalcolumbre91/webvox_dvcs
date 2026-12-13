"""Mini FTP do Webvox e gravação segura de transferências."""

from contextlib import closing
from dataclasses import dataclass, replace
import ftplib
from pathlib import Path, PurePosixPath
import re
from time import monotonic
from urllib.parse import unquote, urlsplit

from exportacao import staged_output


@dataclass(frozen=True)
class FtpRequest:
    host: str
    port: int
    path: str
    user: str
    password: str | None

    @classmethod
    def parse(cls, address):
        parts = urlsplit(address)
        host = parts.hostname
        path = unquote(parts.path) or "/"
        user = unquote(parts.username) if parts.username else "anonymous"
        password = unquote(parts.password) if parts.password is not None else None
        if (parts.scheme != "ftp" or not host or parts.query or
                any(ord(char) < 32 or ord(char) == 127
                    for char in address + path + user + (password or ""))):
            raise ValueError("Endereço FTP inválido.")
        return cls(host, parts.port if parts.port is not None else 21, path, user, password)

    @property
    def directory(self):
        return self.path.endswith("/")

    @property
    def filename(self):
        name = re.sub(r'[<>:"/\\|?*]', "_", PurePosixPath(self.path).name).rstrip(" .")
        return (name or "diretorio") + ".txt" if self.directory else name or "arquivo"


class TransferCancelled(Exception):
    pass


class TransferFailed(Exception):
    def __init__(self, error):
        token = str(error).partition(" ")[0]
        self.code = token if len(token) == 3 and token.isascii() and token.isdecimal() else ""
        super().__init__(f"Código FTP {self.code}." if self.code else "A conexão FTP foi interrompida.")


class TransferWriteError(OSError):
    pass


class FtpClient:
    @staticmethod
    def receive(request, output, report):
        def write(chunk):
            report(len(chunk))
            try:
                output.write(chunk)
            except OSError as error:
                raise TransferWriteError from error

        try:
            with closing(ftplib.FTP()) as client:
                client.connect(request.host, request.port, timeout=10)
                client.login(request.user, request.password or "anonymous@")
                if request.directory:
                    client.cwd(request.path)
                    command = "LIST"
                else:
                    command = "RETR " + request.path
                client.retrbinary(command, write)
        except TransferWriteError:
            raise
        except ftplib.all_errors as error:
            raise TransferFailed(error) from error


class TransferProgress:
    def __init__(self, ui):
        self.ui = ui
        self.total = 0
        self.clicks = ui.audio.loading_click
        self.next_click = 0

    def __call__(self, size):
        key = self.ui.key(blocking=False)
        if key == b"\x1b":
            raise TransferCancelled
        if key == b" ":
            self.clicks = not self.clicks
        elif key and key not in (b"\xde", b"\xdf"):
            self.ui.write(f"{self.total} bytes recebidos.")
        self.total += size
        now = monotonic()
        if size and self.clicks and now >= self.next_click:
            self.ui.trace("audio_started", event="loading_click", backend="DVCS")
            self.ui.dvcs.sintClek()
            self.ui.trace("audio", event="loading_click", backend="DVCS")
            self.next_click = now + 1


class FtpDownloads:
    def __init__(self, ui, presentation, client, directory):
        self.ui = ui
        self.presentation = presentation
        self.client = client
        self.directory = directory

    def open(self, address):
        self.presentation.notice("ftp_start", "Mini FTP ativado.")
        try:
            request = FtpRequest.parse(address)
        except ValueError:
            self.ui.write("Endereço FTP inválido.")
            return
        if request.user.casefold() != "anonymous" and request.password is None:
            password = self.ui.password()
            if not password:
                self.presentation.notice("cancel", "Transferência cancelada.")
                return
            request = replace(request, password=password)
        destination = self._destination(request)
        if destination is None:
            return
        overwrite = destination.exists()
        if overwrite and not self.ui.confirm(f"Substituir {destination}?"):
            return

        if request.directory:
            self.presentation.notice("ftp_connect", "Contactando servidor FTP.")
            self.ui.write(request.host)
            self.presentation.notice("ftp_directory", "Recebendo diretório remoto.")
            self.ui.write(request.path)
        else:
            self.ui.write(request.host + request.path, speak=False)
        progress = TransferProgress(self.ui)
        try:
            with staged_output(destination, replace=overwrite) as file:
                progress(0)
                self.client.receive(request, file, progress)
                progress(0)
        except TransferCancelled:
            self.presentation.notice("ftp_interrupted", "Recepção interrompida.")
        except TransferFailed as error:
            if error.code == "550":
                self.presentation.notice("missing_file", "Arquivo ou diretório remoto indisponível.")
            else:
                self.presentation.notice("ftp_failed", "Não foi possível realizar a conexão FTP.")
                if error.code:
                    self.presentation.notice("ftp_reply", "Mensagem do servidor.")
                self.ui.write(str(error))
        except OSError:
            self.presentation.notice("write_error", "Não foi possível gravar a transferência.")
        else:
            self.presentation.notice("ok", "Transferência concluída.")
            self.ui.write(f"{progress.total} bytes gravados em {destination}.")

    def _destination(self, request):
        self.presentation.notice("ftp_destination", "Selecionando arquivo local.")
        self.presentation.player.notice("edit_filename")
        answer = self.ui.edit("Informe o destino da transferência.", str(self.directory / request.filename))
        if answer and answer.strip():
            return Path(answer.strip()).expanduser()
        self.presentation.notice("cancel", "Transferência cancelada.")
