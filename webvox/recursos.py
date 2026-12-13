"""Endereços especiais e abertura fora da janela de leitura."""

import os
from pathlib import Path
from urllib.parse import urlsplit


class ResourceActions:
    def __init__(self, ui, presentation, ftp, launch=os.startfile, mail=None):
        self.ui = ui
        self.presentation = presentation
        self.ftp = ftp
        self.launch = launch
        self.mail = mail

    def handle(self, address):
        scheme = address.partition(":")[0].lower()
        if scheme == "ftp":
            self.ftp.open(address)
            return True
        if scheme == "mailto" and self.mail:
            self.mail.mailto(address)
            return True
        if scheme in {"mms", "rtsp"}:
            self.open_external(address)
            return True
        return False

    def open_field_target(self, target):
        # Texto fornecido por páginas pode conter nomes de programas ou comandos.
        path = Path(target)
        if path.is_absolute() and not target.startswith(("\\", "/")):
            if path.suffix.lower() not in {".txt", ".pdf", ".htm", ".html", ".rtf", ".wav", ".mp3", ".mp4",
                                           ".jpg", ".jpeg", ".png", ".docx", ".odt"} or not path.is_file():
                self.ui.write("Escolha um documento local existente ou um endereço da Web.")
                return
            if self.ui.confirm(f"Abrir o arquivo {path} no aplicativo associado do Windows?"):
                self._launch(str(path))
            return
        self.open_external(target)

    def open_external(self, address):
        try:
            parts = urlsplit(address)
            if (parts.scheme not in {"http", "https", "mms", "rtsp"} or not parts.hostname or
                    parts.username is not None or any(ord(char) < 32 for char in address)):
                raise ValueError
        except ValueError:
            self.ui.write("Selecione um elo HTTP, HTTPS, MMS ou RTSP para abrir fora do Webvox.")
            return
        if self.ui.confirm(f"Abrir o elo de {parts.hostname} no aplicativo associado do Windows?"):
            self._launch(address)

    def _launch(self, address):
        try:
            self.launch(address)
        except OSError:
            self.presentation.notice("external_error", "O Windows não conseguiu abrir o elo.")
        else:
            self.presentation.notice("external_open", "Aplicativo externo ativado.")
