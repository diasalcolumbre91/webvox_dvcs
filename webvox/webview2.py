"""Adapta o controle WebView2 ao navegador usado pela sessão de leitura."""

from base64 import b64decode
from functools import partial
import json
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit

from canal_webview2 import WebViewConnection, WebViewProcess
from driver import FORMATTED_INPUTS, WATCH_VALIDATION, WRITE_RICH_TEXT
from transporte import BrowserError


DISCONNECTED = {"transport closed", "browser process failed"}
SLOW_RESPONSE = {"transport timeout", "timeout"}


_SCRIPT_ELEMENT = """
    const [id, documentId, ...params] = arguments;
    const state = window[Symbol.for('webvox.reader')];
    const node = state?.nodes.get(id);
    if (state?.document !== documentId || !node?.isConnected) return null;
    return {value: (function() {
"""
_FRAME_INDEX = """
    const child = node.contentWindow;
    if (!child) return null;
    for (let index = 0; index < window.frames.length; index++) {
        if (window.frames[index] === child) return index;
    }
    return null;
"""
_WRITE_TEXT = """
    const [value, expectedType, oneTimeCode] = params;
    const editable = () => node.isConnected && node.type === expectedType &&
        (!oneTimeCode || node.matches('input[autocomplete~="one-time-code" i]')) &&
        !node.readOnly && !node.matches(':disabled, [aria-disabled=true], [aria-readonly=true]');
    if (!editable() || (node.maxLength >= 0 && value.length > node.maxLength)) return false;

    // Escrever em .value também altera o valor de referência de campos controlados.
    // Edite a seleção pelo Chromium, no mesmo comando que confere o destino da senha.
    const root = node.getRootNode();
    node.focus();
    if (root.activeElement !== node || !editable()) return false;
    try {
        node.select();
        if (root.activeElement !== node || !editable()) return false;
        if (!document.execCommand(value ? 'insertText' : 'delete', false, value)) return false;
    } finally {
        if (root.activeElement === node) node.blur();
    }
    if (!node.isConnected) return true;
    if (expectedType === 'password' || oneTimeCode) return node.value === value;
    return !value || !!node.value;
"""

_CLICK_SUBMIT = WATCH_VALIDATION + """
    // O site pode processar ou cancelar o envio no próprio clique. Nunca envie duas vezes.
    try {
        node.click();
    } finally {
        validation.controller.abort();
    }
    return validation.message;
"""


class PageItems:
    """Reconstrói uma lista nova preservando os itens intactos do mapa em leitura."""

    def __init__(self):
        self.version = None
        self.items = []

    def merge(self, page, since):
        base = page.pop("baseVersion", None)
        if base is not None:
            if not since:
                raise BrowserError("A página não informou o mapa completo.", "invalid response")
            if base != since or self.version != base:
                return False
            page["items"] = self._expand(page["items"])
        self.version = page.get("version")
        self.items = page.get("items", [])
        return True

    def _expand(self, changes):
        result = []
        available = len(self.items)
        for part in changes:
            if isinstance(part, dict):
                result.append(part)
                continue
            if not isinstance(part, list) or len(part) != 2:
                raise BrowserError("Intervalo de leitura inválido.", "invalid response")
            first, stop = part
            if (type(first) is not int or type(stop) is not int or not 0 <= first < stop <= len(self.items)
                    or stop - first > available):
                raise BrowserError("Intervalo de leitura inválido.", "invalid response")
            available -= stop - first
            result.extend(self.items[first:stop])
        return result


class WebViewBrowser:
    def __init__(self, executable, profile, downloads=None, *, interactive_authentication=False, accept_language=None):
        root = Path(getattr(__loader__, "archive", __file__)).resolve().parent
        self.script = (root / "pagina.js").read_text(encoding="utf-8")
        self._reader_generation = None
        self._frame_stack = []
        self.downloads = downloads
        self._top_address = None
        self._items = PageItems()
        self._delays = 0
        self._retry_after = 0
        options = {"downloadDirectory": str(downloads.directory.resolve())} if downloads is not None else {}
        if interactive_authentication:
            options["interactiveAuthentication"] = True
        if accept_language:
            options["acceptLanguage"] = accept_language
        self.driver = WebViewConnection(partial(WebViewProcess, executable, profile), options)
        self.capabilities = {"browserName": "webview2", "browserVersion": self.driver.version}

    @property
    def tab(self):
        generation = self.driver.generation
        return "webview2" if generation == 1 else f"webview2-{generation}"

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.driver.close()

    def cancel_download(self, guid):
        self.driver.request("cancelDownload", downloadId=guid, timeout=2)

    def stop_loading(self):
        # Stop costuma ser atendido entre duas consultas de progresso. Se
        # o conector travou, o cancelamento precisa liberar o comando em curso.
        try:
            self.driver.request("stop", timeout=0.25)
        except BrowserError as error:
            if error.code not in DISCONNECTED | SLOW_RESPONSE | {"renderer exited"}:
                raise
            self.driver.disconnect()
            return True
        return False

    def handle(self):
        return self.tab

    @property
    def frames(self):
        return tuple(key for key, _ in self._frame_stack)

    def _frame_options(self):
        return {"frameId": self._frame_stack[-1][1]} if self._frame_stack else {}

    def _reconnect(self):
        if self.downloads is not None and self.downloads.current:
            self.downloads.finish(self.downloads.current.guid)
        self.driver.connect()
        self._frame_stack.clear()
        self._items = PageItems()
        self._delays = 0

    def navigate(self, address, *, transfer=None):
        try:
            scheme = urlsplit(address).scheme
        except ValueError as error:
            raise BrowserError("O endereço informado é inválido.") from error
        if scheme not in {"http", "https", "file"}:
            raise BrowserError("Digite um endereço HTTP ou HTTPS, ou um endereço file://.")
        self._retry_after = 0
        if self._delays >= 2 or not self.driver.connected:
            self._reconnect()
        try:
            self._open(address, transfer)
        except BrowserError as error:
            if error.code not in DISCONNECTED or not self.driver.connected:
                raise
            self._reconnect()
            self._open(address, transfer)

    def _open(self, address, transfer=None):
        state = self.driver.request("transfer" if transfer else "navigate", url=address)
        while transfer and state.get("pending"):
            transfer.counts = (state["received"], state["total"])
            state = self.driver.request("progress")
        self._check_navigation(state)
        if not state.get("download"):
            self._frame_stack.clear()

    def back(self):
        self._check_navigation(self.driver.request("back", **self._frame_options()))

    def reload(self):
        path = self.frames
        self._retry_after = 0
        if self._delays >= 2 and self._top_address:
            self._reconnect()
            self._open(self._top_address)
        else:
            try:
                self._check_navigation(self.driver.request("reload"))
            except BrowserError as error:
                if error.code not in DISCONNECTED or not self._top_address:
                    raise
                self._reconnect()
                self._open(self._top_address)
        self.focus_frames(path)

    @staticmethod
    def _check_navigation(state):
        if not state.get("download") and state.get("error") and not state.get("status"):
            raise BrowserError(f"O WebView2 não conseguiu abrir a página ({state['error']}).", "navigation failed")

    def execute(self, script, *args, timeout=25, follow_new_window=False):
        # O extrator compartilhado usa o mesmo objeto arguments que recebe no ChromeDriver.
        source = "(function() {\n" + script + "\n}).apply(null, " + json.dumps(args) + ")"
        return self.driver.request("execute", timeout=timeout, script=source, followNewWindow=follow_new_window,
                                   **self._frame_options())

    def media_action(self, script, *args):
        source = "(function() {\n" + script + "\n}).apply(null, " + json.dumps(args) + ")"
        return self.driver.request("media", timeout=5, script=source, **self._frame_options())

    def snapshot(self, *, timeout=25, since=None):
        if not since:
            return self._snapshot(timeout, since)
        try:
            page = self._snapshot(timeout, since)
            self._delays = 0
            # Uma observação bem-sucedida demonstra que o novo documento
            # responde. Uma falha posterior já não é um ciclo de reinícios.
            self._retry_after = 0
            return page
        except BrowserError as error:
            if error.code in SLOW_RESPONSE:
                self._delays += 1
                if self._delays < 3:
                    raise BrowserError(str(error), "transport timeout") from error
            elif error.code not in DISCONNECTED and error.code != "renderer exited":
                raise
            if not self._top_address:
                raise
            if monotonic() < self._retry_after:
                return None
            return self._recover(error.code)

    def _recover(self, reason):
        # Só reabra o endereço já lido. Não repita cliques, formulários,
        # autenticação nem comandos de edição que possam ter sido atendidos.
        address, path = self._top_address, self.frames
        self._retry_after = monotonic() + 30
        self._reconnect()
        self._open(address)
        try:
            self.focus_frames(path)
        except BrowserError as error:
            if error.code != "no such frame":
                raise
        page = self._snapshot(10, None)
        return {**page, "recovered": reason}

    def _read_page(self, timeout, since):
        # O código do extrator é constante, inclusive ao mudar de documento.
        # Depois da primeira leitura basta enviar a versão e o quadro atual.
        options = self._frame_options()
        generation = self.driver.generation
        if self._reader_generation != generation:
            guard = "if (!document.documentElement || document.readyState === 'loading') return false;"
            options["script"] = "(function() {\n" + guard + "\n" + self.script + "\n})"
        page = self.driver.request("snapshot", timeout=timeout, parameters=[since, True], observing=bool(since), **options)
        self._reader_generation = generation
        return page

    def _snapshot(self, timeout, since):
        deadline = monotonic() + timeout
        while (remaining := deadline - monotonic()) > 0:
            try:
                page = self._read_page(remaining, since)
            except BrowserError as error:
                self._discard_closed_frame(error)
                since = None
                continue
            if isinstance(page, dict):
                if not self._items.merge(page, since):
                    # A observação que produziu a base pode ter sido descartada.
                    since = None
                    continue
                if self.downloads is not None:
                    page["download_started"] = self._collect_downloads(deadline - monotonic())
                if not self.frames:
                    self._top_address = page.get("url")
                return {**page, "frames": self.frames, "tab": self.tab, "top_address": self._top_address}
            if page is None and since:
                if self.downloads is not None:
                    self._collect_downloads(deadline - monotonic())
                return None
            sleep(min(0.025, remaining))
        raise BrowserError("O documento do WebView2 ainda não está pronto.", "transport timeout")

    def _collect_downloads(self, timeout):
        return self.downloads.collect(self.driver.request("downloads", timeout=timeout))

    def _discard_closed_frame(self, error):
        if not self._frame_stack or error.code != "no such frame":
            raise error
        self._frame_stack.pop()

    def _operate(self, item, script, *params, follow_new_window=False):
        source = _SCRIPT_ELEMENT + script + "\n}).call(null)};"
        result = self.execute(source, item["node"], item["document"], *params, follow_new_window=follow_new_window)
        if result is None:
            raise BrowserError("O elemento mudou. Localize o controle atualizado.", "stale element reference")
        return result.get("value")

    def _wait_for_action(self, before, transfer=None):
        started = monotonic()
        canceled_at = None
        revision = before.get("revision")
        while True:
            try:
                options = self._frame_options()
                if revision is not None:
                    options["sinceRevision"] = revision
                state = self.driver.request("state", timeout=2, **options)
                revision = state.get("revision")
            except BrowserError as error:
                self._discard_closed_frame(error)
                continue
            if state.get("downloadRevision") != before.get("downloadRevision"):
                return
            elapsed = monotonic() - started
            moved = any(state.get(key) != before.get(key) for key in
                        ("navigationId", "url", "topNavigationId", "topUrl"))
            if moved:
                if transfer and (progress := state.get("progress")):
                    transfer.counts = (progress["received"], progress["total"])
                # O WebView2 pode cancelar a navegação antes de sinalizar que a resposta virou um anexo.
                if (self.downloads is not None and not state.get("status") and
                        state.get("error") in {"OperationCanceled", "ConnectionAborted"}):
                    if canceled_at is None:
                        canceled_at = elapsed
                    if elapsed - canceled_at < 0.25:
                        sleep(0.025)
                        continue
                self._check_navigation(state)
                if state.get("completed") or state["ready"]:
                    return
            elif elapsed >= 0.25:
                return
            if elapsed >= 15:
                raise BrowserError("O WebView2 ainda não concluiu a abertura da página.", "timeout")
            if revision is None:
                sleep(0.025)

    def activate_link(self, item, *, transfer=None):
        before = self.driver.request("state", **self._frame_options())
        try:
            self.click(item)
        except BrowserError as error:
            if error.code != "stale element reference":
                raise
            page = self.snapshot()
            matches = [candidate for candidate in page["items"] if candidate["kind"] == "link"
                       and candidate["key"] == item["key"] and candidate.get("href") == item.get("href")]
            if page["document"] != item["document"] or len(matches) != 1 or matches[0].get("disabled"):
                raise
            self.click(matches[0])
        self._wait_for_action(before, transfer)
        return False

    def click(self, item):
        self._operate(item, "node.click();", follow_new_window=True)
        return False

    def set_toggle(self, item, checked):
        self._operate(
            item,
            "if (!node.matches(':disabled, [aria-disabled=true], [readonly]') && node.checked !== params[0]) node.click();",
            checked, follow_new_window=True,
        )

    def edit(self, item, value):
        input_type = item.get("inputType")
        if input_type == "file":
            return self._select_file(item, value)
        if input_type == "contenteditable":
            if not self._operate(item, "const [value] = params;" + WRITE_RICH_TEXT, value):
                raise BrowserError("O navegador não conseguiu atualizar a área de edição.")
            return
        if input_type not in FORMATTED_INPUTS:
            if not self._operate(item, _WRITE_TEXT, value, input_type, item.get("oneTimeCode", False)):
                raise BrowserError("O navegador não conseguiu preencher o campo. Confira o controle e tente novamente.")
            return
        updated = self._operate(
            item,
            """
            const [value] = params;
            const previous = node.value;
            node.value = value;
            if (node.value !== value) {
                node.value = previous;
                return false;
            }
            for (const type of ['input', 'change']) node.dispatchEvent(new Event(type, {bubbles: true}));
            return true;
            """,
            value,
        )
        if updated is not True:
            raise BrowserError("Informe o valor no formato aceito pelo campo, como o valor atual.")

    def _select_file(self, item, value):
        path = Path(value)
        if not path.is_absolute() or not path.is_file():
            raise BrowserError("Informe o caminho absoluto de um arquivo existente.")
        self.driver.request("selectFile", node=item["node"], documentId=item["document"],
                            filePath=str(path.resolve(strict=True)), **self._frame_options())

    def submit(self, item):
        before = self.driver.request("state", **self._frame_options())
        error = self._operate(item, _CLICK_SUBMIT, follow_new_window=True)
        if not error:
            self._wait_for_action(before)
        return error

    def select(self, choice):
        self._operate(
            choice,
            """
            const select = node.closest('select');
            if (!select) return;
            node.selected = !select.multiple || !node.selected;
            for (const type of ['input', 'change']) select.dispatchEvent(new Event(type, {bubbles: true}));
            """,
        )

    def reset_form(self, item):
        return self._operate(
            item,
            """
            const form = node.form;
            if (!form) return null;
            let reset;
            const capture = event => { reset = event; };
            form.addEventListener('reset', capture, true);
            try {
                node.click();
                return reset && !reset.defaultPrevented ? state.ids.get(form) ?? null : null;
            } finally {
                form.removeEventListener('reset', capture, true);
            }
            """,
        )

    def enter_frame(self, item):
        index = self._operate(item, _FRAME_INDEX)
        if index is None:
            raise BrowserError("O quadro selecionado saiu da página.", "no such frame")
        frame_id = self.driver.request("frame", index=index, **self._frame_options())
        if type(frame_id) is not int or frame_id < 0:
            raise BrowserError("O WebView2 retornou um quadro inválido.", "invalid response")
        self._frame_stack.append((item["key"], frame_id))

    def focus_frames(self, path):
        self._frame_stack.clear()
        for depth, key in enumerate(path):
            page = self.snapshot()
            frame = next((item for item in page["items"] if item["kind"] == "frame" and item["key"] == key), None)
            if frame is None or len(self._frame_stack) != depth:
                raise BrowserError("O quadro selecionado saiu da página.", "no such frame")
            self.enter_frame(frame)

    def close_tab(self, previous):
        if previous != self.tab:
            raise BrowserError("A sessão do WebView2 mantém uma única janela.")

    def alert(self):
        return self.driver.request("alert")

    def authentication(self):
        return self.driver.request("authentication")

    def answer_authentication(self, challenge, username=None, password=None):
        self.driver.request("answerAuthentication", authenticationId=challenge, username=username, password=password)

    def answer_alert(self, accept):
        action = "acceptAlert" if accept else "dismissAlert"
        self.driver.request(action)

    def original_source(self, expected_url=None):
        response = self.driver.request("originalSource", url=expected_url, timeout=15, **self._frame_options())
        try:
            encoded = b64decode(response["body"], validate=True)
            if not response.get("binary"):
                text = encoded.decode("utf-8")
                if "\ufffd" in text:
                    raise ValueError("A fonte contém caracteres de substituição.")
                encoded = text.encode(response["charset"])
            length = response.get("length")
            if length is not None and length != len(encoded):
                raise ValueError("O tamanho original da fonte diverge.")
            return encoded
        except (ValueError, TypeError, LookupError) as error:
            raise BrowserError("O WebView2 retornou uma fonte cuja codificação não pôde ser preservada.",
                               "source unavailable") from error
