"""Adapta o controle WebView2 ao navegador usado pela sessão de leitura."""

from base64 import b64decode
from contextlib import suppress
import json
from pathlib import Path
from queue import Empty, Queue
import subprocess
from threading import RLock, Thread
from time import monotonic, sleep
from urllib.parse import urlsplit

from driver import FORMATTED_INPUTS, WRITE_RICH_TEXT
from transporte import BrowserError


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


class WebViewProcess:
    """Troca mensagens com o host x86 por uma conexão privada de entrada e saída."""

    def __init__(self, executable, profile):
        self.process = subprocess.Popen(
            [str(Path(executable).resolve()), str(Path(profile).resolve())],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.lock = RLock()
        self.responses = Queue()
        self.request_id = 0
        self.reader = Thread(target=self._read, name="webvox-webview2-stdout", daemon=True)
        self.reader.start()

    def _read(self):
        try:
            with self.process.stdout as stream, suppress(OSError):
                for line in stream:
                    self.responses.put(line)
        finally:
            self.responses.put(None)

    def request(self, method, *, timeout=25, **parameters):
        with self.lock:
            self.request_id += 1
            request_id = self.request_id
            message = {"id": request_id, "method": method, **parameters}
            try:
                self.process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
                self.process.stdin.flush()
            except (OSError, ValueError) as error:
                raise BrowserError("A comunicação com o WebView2 foi encerrada.", "transport closed") from error
            deadline = monotonic() + timeout
            while True:
                try:
                    line = self.responses.get(timeout=max(0, deadline - monotonic()))
                except Empty as error:
                    raise BrowserError("Tempo de resposta do WebView2 excedido.", "transport timeout") from error
                if line is None:
                    self.responses.put(None)
                    raise BrowserError("O WebView2 foi encerrado.", "transport closed")
                try:
                    response = json.loads(line)
                    response_id = response["id"]
                    if isinstance(response_id, int) and response_id < request_id:
                        continue
                    if response_id != request_id:
                        raise ValueError
                    if "error" in response:
                        error = response["error"]
                        raise BrowserError(error["message"], error["code"])
                    return response["result"]
                except (ValueError, KeyError, TypeError) as error:
                    raise BrowserError("O WebView2 retornou uma resposta inválida.", "invalid response") from error

    def close(self):
        with self.lock:
            if self.process.poll() is None:
                with suppress(BrowserError):
                    self.request("close", timeout=1)
                try:
                    self.process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    self.process.terminate()
                    self.process.wait(timeout=5)
            with suppress(OSError):
                self.process.stdin.close()
        self.reader.join(timeout=1)


class WebViewBrowser:
    tab = "webview2"
    can_read_frames = True

    def __init__(self, executable, profile, downloads=None, *, interactive_authentication=False, accept_language=None):
        root = Path(getattr(__loader__, "archive", __file__)).resolve().parent
        self.script = (root / "pagina.js").read_text(encoding="utf-8")
        self._frame_stack = []
        self.downloads = downloads
        self.driver = WebViewProcess(executable, profile)
        try:
            options = {"downloadDirectory": str(downloads.directory.resolve())} if downloads is not None else {}
            if interactive_authentication:
                options["interactiveAuthentication"] = True
            if accept_language:
                options["acceptLanguage"] = accept_language
            result = self.driver.request("init", **options)
            self.capabilities = {"browserName": "webview2", "browserVersion": result["version"]}
        except (KeyError, TypeError) as error:
            self.close()
            raise BrowserError("O WebView2 não informou sua versão.", "invalid response") from error
        except (BrowserError, OSError):
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.driver.close()

    def show_window(self):
        self.driver.request("show")

    def cancel_download(self, guid):
        self.driver.request("cancelDownload", downloadId=guid, timeout=2)

    def stop_loading(self):
        self.driver.request("stop", timeout=2)

    def handle(self):
        return self.tab

    @property
    def frames(self):
        return tuple(key for key, _ in self._frame_stack)

    def _frame_options(self):
        return {"frameId": self._frame_stack[-1][1]} if self._frame_stack else {}

    def navigate(self, address, *, transfer=None):
        try:
            scheme = urlsplit(address).scheme
        except ValueError as error:
            raise BrowserError("O endereço informado é inválido.") from error
        if scheme not in {"http", "https", "file"}:
            raise BrowserError("Digite um endereço HTTP ou HTTPS, ou um endereço file://.")
        if transfer is None:
            state = self.driver.request("navigate", url=address)
        else:
            state = self.driver.request("transfer", url=address)
            while state.get("pending"):
                transfer.counts = (state["received"], state["total"])
                state = self.driver.request("progress")
        self._check_navigation(state)
        if not state.get("download"):
            self._frame_stack.clear()

    def back(self):
        self._check_navigation(self.driver.request("back", **self._frame_options()))

    def reload(self):
        path = self.frames
        self._check_navigation(self.driver.request("reload"))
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
        script = (
            "if (!document.documentElement || document.readyState === 'loading') return false;\n" + self.script
        )
        deadline = monotonic() + timeout
        while (remaining := deadline - monotonic()) > 0:
            try:
                page = self.execute(script, since, timeout=remaining)
            except BrowserError as error:
                self._discard_closed_frame(error)
                since = None
                continue
            if isinstance(page, dict):
                if self.downloads is not None:
                    page["download_started"] = self._collect_downloads(remaining)
                return {**page, "frames": self.frames, "tab": self.tab}
            if page is None and since:
                if self.downloads is not None:
                    self._collect_downloads(remaining)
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
        while True:
            try:
                state = self.driver.request("state", timeout=2, **self._frame_options())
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
        if item.get("inputType") == "file":
            return self._select_file(item, value)
        if item.get("inputType") == "contenteditable":
            if not self._operate(item, "const [value] = params;" + WRITE_RICH_TEXT, value):
                raise BrowserError("O navegador não conseguiu atualizar a área de edição.")
            return
        updated = self._operate(
            item,
            """
            const [value, exact] = params;
            const previous = node.value;
            node.value = value;
            if (exact && node.value !== value) {
                node.value = previous;
                return false;
            }
            for (const type of ['input', 'change']) node.dispatchEvent(new Event(type, {bubbles: true}));
            return true;
            """,
            value, item.get("inputType") in FORMATTED_INPUTS,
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
        error = self._operate(
            item,
            """
            const form = node.form;
            if (!form) {
                node.click();
                return null;
            }
            HTMLFormElement.prototype.requestSubmit.call(form, node);
            if (form.noValidate || node.formNoValidate) return null;
            const field = Array.from(form.elements).find(item => item.willValidate && !item.validity.valid);
            return field?.validationMessage ?? null;
            """,
            follow_new_window=True,
        )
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
