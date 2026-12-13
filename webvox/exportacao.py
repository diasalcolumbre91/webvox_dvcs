"""Gravação do conteúdo lido, da fonte do Chrome e da área de transferência."""

from contextlib import contextmanager
from ctypes import wstring_at, WinDLL, WinError, c_size_t, memmove, wintypes
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile
from urllib.parse import unquote, urlsplit

from preferencias import editor_command
from transporte import BrowserError


_user = WinDLL("user32", use_last_error=True)
_user.CreateWindowExW.argtypes = (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                 wintypes.INT, wintypes.INT, wintypes.INT, wintypes.INT,
                                 wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID)
_user.CreateWindowExW.restype = wintypes.HWND
_user.DestroyWindow.argtypes = (wintypes.HWND,)
_user.OpenClipboard.argtypes = (wintypes.HWND,)
_user.CloseClipboard.argtypes = ()
_user.EmptyClipboard.argtypes = ()
_user.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
_user.SetClipboardData.restype = wintypes.HANDLE

_kernel = WinDLL("kernel32", use_last_error=True)
_kernel.GlobalAlloc.argtypes = (wintypes.UINT, c_size_t)
_kernel.GlobalAlloc.restype = wintypes.HGLOBAL
_kernel.GlobalLock.argtypes = (wintypes.HGLOBAL,)
_kernel.GlobalLock.restype = wintypes.LPVOID
_kernel.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
_kernel.GlobalFree.argtypes = (wintypes.HGLOBAL,)
_kernel.GlobalFree.restype = wintypes.HGLOBAL

_GMEM_MOVEABLE = 0x0002
_CF_UNICODETEXT = 13


def reading_text(page, include_links=False):
    lines = []
    links = []
    for item in page["items"]:
        if item["kind"] in {"end", "form_end"}:
            continue
        line = item["text"]
        if include_links and item["kind"] == "link" and item.get("href"):
            links.append(item["href"])
            line += f" [{len(links)}]"
        lines.append(line)
    if links:
        lines.extend(["", "Referências"])
        lines.extend(f"[{index}] {url}" for index, url in enumerate(links, 1))
    return "\r\n".join([*lines, ""])


def clipboard_text():
    _user.GetClipboardData.argtypes = (wintypes.UINT,)
    _user.GetClipboardData.restype = wintypes.HANDLE
    if not _user.OpenClipboard(None):
        return ""
    try:
        handle = _user.GetClipboardData(_CF_UNICODETEXT)
        address = handle and _kernel.GlobalLock(handle)
        if not address:
            return ""
        try:
            return wstring_at(address)
        finally:
            _kernel.GlobalUnlock(handle)
    finally:
        _user.CloseClipboard()


def copy_to_clipboard(text):
    data = (text + "\0").encode("utf-16-le")
    # O Windows exige um HWND para transferir a propriedade dos dados.
    owner = _user.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
    if not owner:
        raise WinError()
    memory = _kernel.GlobalAlloc(_GMEM_MOVEABLE, len(data))
    try:
        if not memory:
            raise WinError()
        address = _kernel.GlobalLock(memory)
        if not address:
            raise WinError()
        try:
            memmove(address, data, len(data))
        finally:
            _kernel.GlobalUnlock(memory)
        if not _user.OpenClipboard(owner):
            raise WinError()
        try:
            if not _user.EmptyClipboard() or not _user.SetClipboardData(_CF_UNICODETEXT, memory):
                raise WinError()
            memory = None  # O sistema recebeu a alocação.
        finally:
            _user.CloseClipboard()
    finally:
        if memory:
            _kernel.GlobalFree(memory)
        _user.DestroyWindow(owner)


@contextmanager
def staged_output(path, replace):
    file = NamedTemporaryFile(dir=path.parent, prefix="webvox-", delete=False)
    temporary = Path(file.name)
    try:
        with file:
            yield file
        if replace:
            temporary.replace(path)
        else:
            # No Windows, rename falha se outra instância já criou o destino.
            temporary.rename(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_page(path, content, replace):
    with staged_output(path, replace) as file:
        file.write(content)


def append_text(path, text):
    previous = path.read_bytes()
    try:
        previous.decode("utf-8")
    except UnicodeDecodeError:
        encoding = "cp1252"
    else:
        encoding = "utf-8"
    return previous + ("\r\n" + text).encode(encoding)


class PageExports:
    def __init__(self, browser, ui, presentation, clipboard=copy_to_clipboard, drafts=None):
        self.browser = browser
        self.ui = ui
        self.presentation = presentation
        self.clipboard = clipboard
        self.drafts = drafts

    def edit(self, page):
        if not self._loaded(page):
            return
        self.presentation.player.notice("ask_references")
        choice = self.ui.choose("Referências no texto", ["Incluir", "Omitir"], start=1,
                                shortcuts={b"s": "include", b"n": "omit"})
        if choice is None:
            self.presentation.notice("cancel", "Abertura do editor cancelada.")
            return
        include_links = choice[0] == "include" if isinstance(choice, tuple) else choice == 0
        try:
            self.drafts.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=self.drafts, prefix="pagina-", suffix=".txt", delete=False) as file:
                file.write(reading_text(page, include_links).encode("utf-8-sig"))
        except OSError:
            self.presentation.notice("text_write_error", "Não foi possível gravar o texto para edição.")
            return
        shell = editor_command(self.ui.dvcs.sintAmbiente)
        self.presentation.player.notice("opening_editor")
        try:
            subprocess.Popen([shell, file.name])
        except OSError:
            self.presentation.notice("editor_error", "Não foi possível abrir o editor configurado.")
        self.ui.write(f"Texto disponível em {file.name}.")

    def copy(self, page):
        if self._loaded(page) and self._copy_text(reading_text(page), "a página"):
            self.presentation.notice("copied", "Texto da página copiado.")

    def copy_link(self, address):
        if not address:
            self.ui.write("Nenhum elo foi lido.")
            return
        if self._copy_text(address, "o endereço do elo"):
            self.presentation.player.copy_confirmation()
            self.ui.write("Endereço do elo copiado.", speak=False)

    def _copy_text(self, text, target):
        try:
            self.clipboard(text)
        except OSError as error:
            self.presentation.notice("clipboard_error", f"Não foi possível copiar {target}.")
            self.ui.write(str(error))
            return False
        return True

    def save(self, page, original=False):
        if not self._loaded(page):
            return
        try:
            path = self._destination(page["url"], original)
            if path is None:
                return
            mode = self._mode(path, original)
            if mode == "cancel":
                self.presentation.notice("cancel", "Gravação cancelada.")
                return
            if original:
                content = self.browser.original_source(expected_url=page["url"])
            else:
                self.presentation.player.notice("ask_references")
                text = reading_text(page, self.ui.confirm("Incluir os endereços dos elos?"))
                content = append_text(path, text) if mode == "append" else text.encode("utf-8")
            write_page(path, content, replace=mode != "new")
        except BrowserError as error:
            self.presentation.notice("source_unavailable", "A fonte da página não está disponível.")
            self.ui.write(str(error))
        except (OSError, UnicodeError) as error:
            event = "write_error" if original else "text_disk_error"
            self.presentation.notice(event, "Não foi possível gravar a página.")
            self.ui.write(str(error))
        else:
            self.presentation.notice("ok", f"Página gravada em {path}.")

    def _loaded(self, page):
        if page:
            return True
        self.presentation.notice("no_page", "Use T para abrir uma página.")
        return False

    def _destination(self, url, original):
        self.presentation.player.notice("save_original" if original else "save_text")
        self.presentation.player.notice("edit_filename" if original else "save_filename")
        name = Path(unquote(urlsplit(url).path)).name or "pagina"
        suffix = ".html" if original else ".txt"
        suggested = name if original and Path(name).suffix else Path(name).with_suffix(suffix).name
        value = self.ui.edit("Informe o nome do arquivo a gravar.", suggested)
        if not value or not value.strip():
            return None
        path = Path(value.strip()).expanduser()
        return path if path.suffix else path.with_suffix(suffix)

    def _mode(self, path, original):
        if not path.exists():
            return "new"
        if original:
            self.presentation.player.notice("existing_file")
            self.presentation.player.notice("overwrite_file")
            return "write" if self.ui.confirm(f"Substituir {path}?") else "cancel"
        self.presentation.player.notice("replace_or_append")
        choice = self.ui.choose(f"O arquivo {path} já existe", ["Substituir", "Adicionar", "Desistir"], 2,
                                shortcuts={b"l": "write", b"a": "append", b"d": "cancel"})
        if isinstance(choice, tuple):
            return choice[0]
        return ("write", "append", "cancel")[choice] if choice is not None else "cancel"
