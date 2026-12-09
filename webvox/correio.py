"""Composição de cartas pelo DVCS e envio pelo servidor configurado no Cartavox."""

from base64 import b64decode
from binascii import Error as Base64Error
from contextlib import closing, suppress
from dataclasses import dataclass
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from io import StringIO
from pathlib import Path, PurePosixPath
import smtplib
import ssl
import subprocess
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, unquote, urlsplit

from exportacao import reading_text
from transporte import BrowserError


_LEGACY_LINE_TRANSLATION = str.maketrans(
    "abcdefghijklmnopqrstuvwxyzÁÃÀáãàÉÊéêÍíÓÕóõÚúÇç",
    "ABCDEFGHIJKLMNOPQRSTUVWXYZAAAAAAEEEEIIOOOOUUCC",
    "".join(map(chr, range(33))),
)


def mail_exclusions_file(dosvox, windows):
    if not (dosvox / "Dosvox.ini").is_file() and (windows / "Dosvox.ini").is_file():
        dosvox = windows
    return dosvox / "webitens.ini"


def mailbox(value, name=""):
    if any(ord(char) < 32 for char in value.strip()):
        raise ValueError("Endereço de e-mail inválido.")
    label, spec = parseaddr(value, strict=True)
    address = Address(display_name=name or label, addr_spec=spec)
    if not address.username or not address.domain:
        raise ValueError("Informe um endereço de e-mail completo.")
    return address


@dataclass(frozen=True)
class MailSettings:
    host: str
    port: int
    encryption: str
    sender: Address
    username: str

    @classmethod
    def read(cls, get):
        host = get("SERVIDORSMTP").strip()
        if not host or any(char.isspace() for char in host):
            raise ValueError("Configure SERVIDORSMTP no Cartavox.")
        if get("SMTPCOMTLS").upper().startswith("S"):
            encryption, default_port = "STARTTLS", 587
        elif get("USASSL").upper().startswith("S"):
            encryption, default_port = "TLS", 465
        else:
            encryption, default_port = "", 587
        port = int(get("PORTASMTP").strip() or default_port)
        if not 1 <= port <= 65535:
            raise ValueError("Porta SMTP inválida.")
        username = ""
        sender = mailbox(get("ENDERUSUARIO"), get("NOMEUSUARIO"))
        if get("SMTPCOMSENHA").upper().startswith("S"):
            username = get("CONTAUSUARIO").strip() or sender.addr_spec
            if not encryption:
                raise ValueError("Configure STARTTLS ou TLS antes de usar a senha do Cartavox.")
        return cls(host, port, encryption, sender, username)


class SmtpTransport:
    @staticmethod
    def send(settings, message, password):
        context = ssl.create_default_context()
        options = {"timeout": 15}
        factory = smtplib.SMTP
        if settings.encryption == "TLS":
            factory = smtplib.SMTP_SSL
            options["context"] = context
        with closing(factory(settings.host, settings.port, **options)) as client:
            if settings.encryption == "STARTTLS":
                client.starttls(context=context)
                client.ehlo()
            if settings.username:
                client.login(settings.username, password)
            client.send_message(message)
            # A aceitação da mensagem já foi confirmada por DATA. Uma falha em QUIT não deve induzir reenvio.
            with suppress(OSError, smtplib.SMTPException):
                client.quit()


class MailEditorError(RuntimeError):
    pass


class MailActions:
    def __init__(self, browser, ui, presentation, transport, drafts, *, exclusions):
        self.browser = browser
        self.ui = ui
        self.presentation = presentation
        self.transport = transport
        self.drafts = drafts
        self.exclusions = exclusions

    def _get(self, key):
        return self.ui.dvcs.sintAmbiente("CARTAVOX", key)

    def share(self, page):
        if not page:
            self.presentation.notice("no_page", "Use T para abrir uma página.")
            return
        self.presentation.player.notice("mail_format")
        choice = self.ui.choose("Formato da página", ["Original como anexo", "Texto"], start=0,
                                shortcuts={b"o": "original", b"t": "text"})
        if choice is None:
            return
        original = choice[0] == "original" if isinstance(choice, tuple) else choice == 0
        self.presentation.player.notice("mail_recipient")
        recipient = self.ui.edit("Para quem você deseja enviar esta página?")
        if not recipient:
            self._cancel()
            return
        subject = f"Webvox recomenda: {page['url']}"
        attachment = None
        if original:
            try:
                attachment = self.browser.original_source(expected_url=page["url"])
            except BrowserError:
                self.presentation.notice("source_unavailable", "A fonte da página não está disponível.")
                return
            self.presentation.notice("mail_original", "O original será enviado como anexo.")
            body = f"Página recomendada pelo Webvox\n{page['url']}\n"
        else:
            body = reading_text(page)
        filename = PurePosixPath(unquote(urlsplit(page["url"]).path)).name or "pagina.html"
        convert_text = not original and page.get("mime") in {"text/html", "application/xhtml+xml"}
        self._compose(recipient, subject, body, attachment, filename, suggest_subject=True, convert_text=convert_text)

    def mailto(self, href):
        try:
            parts = urlsplit(href)
        except ValueError:
            self.ui.write("Endereço de e-mail inválido.")
            return
        fields = parse_qs(parts.query)
        recipient = unquote(parts.path) or fields.get("to", [""])[0]
        subject = " ".join(fields.get("subject", [""])[0].splitlines())
        self._compose(recipient, subject, fields.get("body", [""])[0], None, "")

    def _subject(self, subject, suggest):
        if suggest:
            self.presentation.player.notice("mail_subject")
            self.presentation.player.notice("mail_yes_no")
            choice = self.ui.choose(f"Assunto da carta {subject}", ["Manter o assunto", "Digitar outro assunto"],
                                    shortcuts={b"s": "keep", b"n": "edit"})
            if choice is None:
                return None
            keep = choice[0] == "keep" if isinstance(choice, tuple) else choice == 0
            if keep:
                return subject
            self.presentation.player.notice("mail_new_subject")
            return self.ui.edit("Digite o novo assunto da carta.")
        self.presentation.player.notice("mail_ask_subject")
        return self.ui.edit("Qual o assunto da carta?", subject)

    def _convert_text(self, body):
        self.presentation.player.notice("mail_default_conversion")
        choice = self.ui.choose("Conversão do texto", ["Conversão padrão", "Excluir linhas conforme webitens.ini"],
                                shortcuts={b"s": "default", b"n": "custom"})
        custom = choice[0] == "custom" if isinstance(choice, tuple) else choice == 1
        if not custom:
            return body
        try:
            data = self.exclusions.read_bytes()
        except OSError:
            self.presentation.notice("mail_keep_default", "Lista de exclusão indisponível. Vou manter a conversão padrão.")
            return body
        try:
            exclusions = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            exclusions = data.decode("cp1252", errors="replace")
        lines = {line.translate(_LEGACY_LINE_TRANSLATION) for line in StringIO(exclusions, newline=None)}
        return "".join(line for line in StringIO(body, newline="")
                       if line.translate(_LEGACY_LINE_TRANSLATION) not in lines)

    def _compose(self, recipient, subject, body, attachment, filename, *, suggest_subject=False, convert_text=False):
        try:
            target = mailbox(recipient)
            settings = MailSettings.read(self._get)
        except (ValueError, HeaderParseError):
            self.ui.write("Confira o endereço do destinatário e as configurações SMTP do Cartavox.")
            return
        subject = self._subject(subject, suggest_subject)
        if subject is None:
            self._cancel()
            return
        if suggest_subject:
            self.presentation.notice("mail_sender", "Seu endereço eletrônico é")
            self.presentation.player.notice("mail_yes_no")
            if not self.ui.confirm(f"Confirma o remetente {settings.sender.addr_spec}?"):
                self._cancel()
                return
        if convert_text:
            body = self._convert_text(body)
        self.presentation.player.notice("mail_edit")
        if self.ui.confirm("Editar a mensagem em um editor de texto?"):
            try:
                body = self._edit_body(body)
            except MailEditorError:
                self.presentation.notice("editor_error", "Não foi possível editar a mensagem.")
                return
            except (OSError, UnicodeError):
                self.presentation.notice("mail_draft_error", "Erro no disco. A carta não foi enviada.")
                return
            if body is None:
                self._cancel()
                return

        if not suggest_subject:
            self.presentation.notice("mail_sender", "Seu endereço eletrônico é")
            self.ui.write(settings.sender.addr_spec)
        self.presentation.player.notice("mail_confirm")
        security = settings.encryption or "conexão sem criptografia"
        if not self.ui.confirm(f"Enviar para {target.addr_spec} por {settings.host} usando {security}?"):
            self._cancel()
            return
        password = self._password() if settings.username else ""
        if settings.username and not password:
            self._cancel()
            return
        message = EmailMessage()
        message["From"] = settings.sender
        message["To"] = target
        message["Subject"] = " ".join(subject.splitlines())
        message["Date"] = formatdate(localtime=True)
        message["Message-ID"] = make_msgid(domain=settings.sender.domain)
        message.set_content(body)
        if attachment is not None:
            message.add_attachment(attachment, maintype="application", subtype="octet-stream", filename=filename)
        self.presentation.notice("mail_sending", "Enviando a carta.")
        try:
            self.transport.send(settings, message, password)
        except smtplib.SMTPConnectError as error:
            self.presentation.notice("mail_server_rejected", "O servidor não aceitou a conexão.")
            self.ui.write(f"Código SMTP {error.smtp_code}.")
        except (OSError, smtplib.SMTPException):
            self.presentation.notice("mail_error", "Erro de comunicação ao enviar a carta.")
        else:
            self.presentation.notice("mail_sent", "Envio concluído.")

    def _edit_body(self, body):
        self.drafts.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.drafts, prefix="carta-", suffix=".txt", delete=False) as file:
            file.write(body.encode("utf-8-sig"))
        editor = self._get("EDITOR").strip() or "notepad.exe"
        self.presentation.player.notice("opening_editor")
        try:
            subprocess.Popen([editor, file.name])
        except OSError as error:
            raise MailEditorError from error
        if self.ui.confirm("Salve a mensagem no editor e volte ao Webvox. Usar o texto gravado?"):
            return Path(file.name).read_text(encoding="utf-8-sig")
        return None

    def _password(self):
        stored = self._get("SCCV").strip()
        if stored:
            try:
                return b64decode(stored, validate=True).decode("cp1252")
            except (Base64Error, UnicodeError, ValueError):
                pass
        return self.ui.password()

    def _cancel(self):
        self.presentation.notice("mail_cancel", "Envio cancelado.")
