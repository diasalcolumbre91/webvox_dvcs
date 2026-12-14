"""Comandos de navegação e interação de uma sessão Chrome."""

from base64 import b64decode
from contextlib import contextmanager, suppress
import os
from pathlib import Path
import re
import subprocess
from threading import RLock
from time import monotonic, sleep
from urllib.parse import quote, urldefrag, urlsplit

from autenticacao_chrome import AUTHENTICATION_TIMEOUT, ChromeAuthentication
from carregamento import ChromeTransfer
from controles import secret_input
from respostas_chrome import ChromeResponses, stop_chrome_loading
from transporte import BrowserError, WebDriverProcess


ELEMENT_KEY = "element-6066-11e4-a52e-4f735466cecf"
# O Chromium edita a seleção sem disparar teclas Enter que podem enviar o formulário.
WRITE_RICH_TEXT = """
    node.focus();
    if (!node.isContentEditable || !node.isConnected) return false;
    const range = document.createRange();
    range.selectNodeContents(node);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    return document.execCommand("insertText", false, value);
"""
# O próprio clique pode cancelar o envio ou pedir a validação de outro formulário.
# Só informe um erro que o navegador detectou durante a ação no formulário certo.
WATCH_VALIDATION = """
    const owner = element => element.form ?? element.closest('form, [role="form"]');
    const form = owner(node);
    const validation = {controller: new AbortController(), message: null};
    node.getRootNode().addEventListener('invalid', event => {
        if (form && owner(event.target) === form) validation.message ??= event.target.validationMessage || null;
    }, {capture: true, signal: validation.controller.signal});
"""
FORMATTED_INPUTS = frozenset({"date", "time", "datetime-local", "month", "week", "color", "range"})
CHROME_START_ARGS = ("--no-first-run", "--no-default-browser-check")
DOCUMENT_REFERENCE = re.compile(r"f\.([A-F0-9]+)\.d\.([A-F0-9]+)\.e\.[0-9]+")


def chrome_document(element):
    # A referência do elemento no ChromeDriver contém os identificadores do quadro e do carregamento.
    match = DOCUMENT_REFERENCE.fullmatch((element or {}).get(ELEMENT_KEY, ""))
    return match.groups() if match else None


def element_path(element):
    return "/element/" + quote(element[ELEMENT_KEY], safe="")


def chrome_binary(root, explicit=None, prefer_installed=False):
    if explicit:
        return explicit
    bundled = root / "navegador/chrome-win32/chrome.exe"
    if bundled.is_file() and not prefer_installed:
        return str(bundled)
    for variable in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        folder = os.environ.get(variable)
        if folder:
            installed = Path(folder) / "Google/Chrome/Application/chrome.exe"
            if installed.is_file():
                return str(installed)
    return str(bundled) if bundled.is_file() else None


def prepare_chrome_profile(chrome, profile, address):
    subprocess.run([os.path.abspath(chrome), *CHROME_START_ARGS, f"--user-data-dir={profile.resolve()}", address],
                   check=True)


class Browser:
    def __init__(self, executable=None, chrome=None, visible=False, minimized=False, downloads=None, proxy=None,
                 profile=None, *, interactive_authentication=False, accept_language=None):
        self.session = None
        self.frames = ()
        self.tab = None
        self.last_url = "about:blank"
        self.downloads = downloads
        self.responses = None
        self.challenger = None
        self.accept_language = accept_language
        self._io = RLock()
        root = Path(getattr(__loader__, "archive", __file__)).resolve().parent
        self.script = (root / "pagina.js").read_text(encoding="utf-8")
        self.driver = WebDriverProcess(executable)
        try:
            options = {"args": list(CHROME_START_ARGS)}
            if not visible:
                options["args"].extend(["--headless", "--window-size=1280,900"])
            elif minimized:
                options["args"].append("--start-minimized")
            if chrome:
                options["binary"] = os.path.abspath(chrome)
            if profile is not None:
                options["args"].append(f"--user-data-dir={profile.resolve()}")
            capabilities = {
                "browserName": "chrome", "pageLoadStrategy": "eager",
                "unhandledPromptBehavior": "ignore", "goog:chromeOptions": options, "webSocketUrl": True,
                "timeouts": {"implicit": 0, "pageLoad": AUTHENTICATION_TIMEOUT * 1000 if interactive_authentication else 15000,
                             "script": 10000},
            }
            if proxy is not None:
                capabilities["proxy"] = proxy
            if downloads is not None:
                options["prefs"] = {"plugins.always_open_pdf_externally": True}
                capabilities["goog:loggingPrefs"] = {"performance": "ALL"}
            result = self.driver.request("POST", "/session", {"capabilities": {"alwaysMatch": capabilities}})
            self.session = result["sessionId"]
            self.capabilities = result["capabilities"]
            if endpoint := self.capabilities.get("webSocketUrl"):
                with suppress(BrowserError):
                    self.responses = ChromeResponses(endpoint)
            if accept_language and self.responses is not None:
                self.responses.set_language(accept_language)
            elif accept_language:
                self.cdp("Network.setExtraHTTPHeaders", headers={"Accept-Language": accept_language})
            self.cdp("Network.enable", maxTotalBufferSize=16 * 1024 * 1024, maxResourceBufferSize=8 * 1024 * 1024)
            if downloads is not None:
                self.cdp("Browser.setDownloadBehavior", behavior="allowAndName",
                         downloadPath=str(downloads.directory), eventsEnabled=True)
            self.tab = self.handle()
            if interactive_authentication:
                debugger = self.capabilities.get("goog:chromeOptions", {}).get("debuggerAddress")
                if not debugger:
                    raise BrowserError("O ChromeDriver não disponibilizou a autenticação HTTP.")
                self.challenger = ChromeAuthentication(debugger, self.tab)
        except (BrowserError, OSError):
            self.close()
            raise

    def command(self, method, path, data=None, *, timeout=25):
        with self._io:
            route = f"/session/{self.session}{path}"
            navigates = method == "POST" and (path in {"/url", "/back", "/refresh"} or
                                             path.startswith("/element/") and path.endswith(("/click", "/value")))
            if self.challenger is not None and navigates:
                with self.challenger.navigation_deadline(self.stop_loading):
                    return self.driver.request(method, route, data, timeout=AUTHENTICATION_TIMEOUT + 5)
            return self.driver.request(method, route, data, timeout=timeout)

    def navigate(self, address, *, transfer=None):
        try:
            parts = urlsplit(address)
        except ValueError as error:
            raise BrowserError("O endereço informado é inválido.") from error
        if parts.scheme not in {"http", "https", "file"}:
            raise BrowserError("Digite um endereço HTTP ou HTTPS, ou um endereço file://.")
        self.focus_frames(())
        try:
            with self.monitor_transfer(transfer):
                self.command("POST", "/url", {"url": address})
        except BrowserError as error:
            if error.code != "timeout" or not self.has_committed_document(address):
                raise

    @contextmanager
    def monitor_transfer(self, transfer):
        monitor = self.challenger if transfer else None
        if monitor:
            monitor.transfer = ChromeTransfer(self.tab, transfer)
        try:
            yield
        finally:
            if monitor:
                monitor.transfer = None

    def has_committed_document(self, requested):
        # Um script ou quadro lento pode exceder o tempo do navegador depois da chegada do documento principal.
        try:
            return self.execute(
                "const here = location.href; "
                "const response = performance.getEntriesByType('navigation')[0]?.responseStatus; "
                "return Boolean(document.body?.firstElementChild && response && "
                "(here === new URL(arguments[0]).href || here !== arguments[1]));",
                requested, self.last_url, timeout=2)
        except BrowserError:
            return False

    def back(self):
        self.focus_frames(())
        self.command("POST", "/back", {})

    def reload(self):
        frames = self.frames
        self.focus_frames(())
        self.command("POST", "/refresh", {})
        self.focus_frames(frames)

    def snapshot(self, *, timeout=25, since=None):
        with self._io:
            return self._snapshot(timeout, since)

    def _snapshot(self, timeout, since):
        try:
            page = self.execute(self.script, *([since] if since else []), timeout=timeout)
        except BrowserError as error:
            if not self.frames or error.code not in {"no such frame", "no such window"}:
                raise
            self.command("POST", "/frame", {"id": None}, timeout=timeout)
            self.frames = ()
            page = self.execute(self.script, timeout=timeout)
        if page is None:
            self.collect_downloads(timeout)
            return None
        if page["top"] and self.frames:
            self.command("POST", "/frame", {"id": None}, timeout=timeout)
            self.frames = ()
        if page["top"]:
            self.last_url = page.get("url", self.last_url)
        if self.downloads is not None:
            page["download_started"] = self.collect_downloads(timeout)
        return {**page, "frames": self.frames, "tab": self.tab}

    def collect_downloads(self, timeout):
        if self.downloads is not None:
            with self._io:
                events = self.driver.request("POST", f"/session/{self.session}/log", {"type": "performance"},
                                             timeout=timeout, decode_downloads=True)
                return self.downloads.collect(events)

    def execute(self, script, *args, timeout=25):
        return self.command("POST", "/execute/sync", {"script": script, "args": args}, timeout=timeout)

    def media_action(self, script, *args):
        finish = (
            "const key = Symbol.for('webvox.media.key'); const request = window[key]; "
            "delete window[key]; request?.restore(); return request?.result ?? {status: 'play_error'};"
        )
        with self._io:
            result = self.execute(script, *args, True, timeout=4)
            if result["status"] != "awaiting_key":
                return result
            try:
                # A tecla do leitor precisa chegar ao Chromium como entrada de usuário para iniciar mídia.
                keys = [{"type": "keyDown", "value": " "}, {"type": "keyUp", "value": " "}]
                self.command("POST", "/actions", {"actions": [{"type": "key", "id": "webvox-media", "actions": keys}]},
                             timeout=4)
            except BrowserError:
                with suppress(BrowserError):
                    self.execute(finish, timeout=4)
                raise
            return self.execute(finish, timeout=4)

    def cdp(self, command, **parameters):
        return self.command("POST", "/goog/cdp/execute", {"cmd": command, "params": parameters})

    def cancel_download(self, guid):
        self.cdp("Browser.cancelDownload", guid=guid)

    def stop_loading(self):
        address = self.capabilities.get("goog:chromeOptions", {}).get("debuggerAddress", "")
        stop_chrome_loading(address, self.tab)

    def original_source(self, expected_url=None):
        with self._io:
            location, url, charset, embedded, element = self.execute(
                "return [location.href, performance.getEntriesByType('navigation')[0]?.name ?? location.href, "
                "document.characterSet, location.href === 'about:srcdoc' ? window.frameElement?.getAttribute('srcdoc') : null,"
                "document.documentElement]"
            )
            current = urldefrag(location).url
            if expected_url and urldefrag(expected_url).url != current:
                raise BrowserError("O documento mudou antes de ser recebido.")
            document = chrome_document(element)
            try:
                source = (embedded.encode(charset) if embedded is not None
                          else self._original_response(document, urldefrag(url).url, charset))
            except (LookupError, UnicodeError) as error:
                raise BrowserError("Não foi possível recuperar a codificação original da página.") from error
            address, active = self.execute("return [location.href, document.documentElement]")
            if urldefrag(address).url != current or chrome_document(active) != document:
                raise BrowserError("O documento mudou antes de ser recebido.")
            return source

    def _original_response(self, document, url, charset):
        if self.responses is not None and document:
            with suppress(BrowserError):
                return self.responses.body(document[1])
        tree = self.cdp("Page.getFrameTree")["frameTree"]
        frame = self._resource_frame(tree, document)
        try:
            result = self.cdp("Page.getResourceContent", frameId=frame["id"], url=url)
            content = result["content"]
        except BrowserError:
            result = self.cdp("Network.getResponseBody", requestId=frame["loaderId"])
            content = result["body"]
        return b64decode(content) if result["base64Encoded"] else content.encode(charset)

    def _resource_frame(self, tree, document):
        if document is None and not self.frames:
            return tree["frame"]
        candidates = [tree]
        while candidates:
            node = candidates.pop()
            frame = node["frame"]
            if (frame["id"], frame.get("loaderId")) == document:
                return frame
            candidates.extend(node.get("childFrames", ()))
        raise BrowserError("O recurso original do quadro não está disponível no Chrome.")

    def element(self, item):
        element = self.execute(
            "const snapshot = window[Symbol.for('webvox.reader')]; "
            "if (snapshot?.document !== arguments[1]) return null; "
            "const node = snapshot.nodes.get(arguments[0]); "
            "return node?.isConnected ? node : null;",
            item["node"], item["document"],
        )
        if not element:
            raise BrowserError("O elemento mudou. Localize o controle atualizado.",
                               "stale element reference")
        return element

    def target(self, item):
        return element_path(self.element(item))

    def enter_frame(self, item):
        self.command("POST", "/frame", {"id": self.element(item)})
        self.frames += (item["key"],)

    def focus_frames(self, path):
        while self.frames != path[:len(self.frames)]:
            self.command("POST", "/frame/parent", {})
            self.frames = self.frames[:-1]
        for key in path[len(self.frames):]:
            frame = next((item for item in self.snapshot()["items"]
                          if item["kind"] == "frame" and item["key"] == key), None)
            if frame is None:
                raise BrowserError("O quadro selecionado saiu da página.", "no such frame")
            self.enter_frame(frame)

    def click(self, item):
        before = self.command("GET", "/window/handles")
        self.command("POST", self.target(item) + "/click", {})
        return self.select_new_tab(before)

    def set_toggle(self, item, checked):
        needs_click = self.execute(
            "const [node, checked] = arguments; "
            "return !node.matches(':disabled, [aria-disabled=true], [readonly]') && node.checked !== checked;",
            self.element(item), checked,
        )
        if needs_click:
            self.click(item)

    def reset_form(self, item):
        # O evento nativo permite distinguir uma limpeza real de um reset cancelado pelo site.
        self.execute(
            "const state = window[Symbol.for('webvox.reader')]; const form = arguments[0].form; "
            "if (!form) return; "
            "state.reset?.controller.abort(); const controller = new AbortController(); "
            "const reset = {controller}; state.reset = reset; "
            "form.addEventListener('reset', event => {reset.event = event; reset.node = state.ids.get(form) ?? 0;}, "
            "{signal: controller.signal, capture: true, once: true});", self.element(item))
        try:
            self.click(item)
        except BrowserError:
            with suppress(BrowserError):
                self._form_reset_result()
            raise
        return self._form_reset_result()

    def _form_reset_result(self):
        return self.execute(
            "const state = window[Symbol.for('webvox.reader')]; const reset = state?.reset; "
            "if (!reset) return null; delete state.reset; reset.controller.abort(); "
            "return reset.event && !reset.event.defaultPrevented ? reset.node : null;")

    def activate_link(self, item, *, transfer=None):
        with self.monitor_transfer(transfer):
            return self._activate_link(item)

    def _activate_link(self, item):
        before = self.command("GET", "/window/handles")
        address = self.execute("return location.href")
        try:
            self.press_link(item)
        except BrowserError as error:
            if error.code != "stale element reference":
                raise
            page = self.snapshot()
            matches = [candidate for candidate in page["items"] if candidate["kind"] == "link"
                       and candidate["key"] == item["key"] and candidate.get("href") == item.get("href")]
            if (page["document"] != item["document"] or len(matches) != 1 or matches[0].get("disabled")):
                raise
            self.press_link(matches[0])
        return self.wait_for_link(item, address, before)

    def wait_for_link(self, item, address, handles):
        started = monotonic()
        appeared = False
        while True:
            appeared = appeared or self.select_new_tab(handles)
            url, document, readable = self.execute(
                "const timing = performance.getEntriesByType('navigation')[0]; "
                "return [location.href, String(performance.timeOrigin), "
                "document.readyState === 'complete' || timing?.domContentLoadedEventEnd > 0];"
            )
            now = monotonic()
            elapsed = now - started
            if appeared or document != item["document"]:
                if elapsed >= 15 or (readable and (url != "about:blank" or elapsed >= 0.25)):
                    return appeared
            elif url != address or elapsed >= 0.25:
                return False
            sleep(0.025)

    def press_link(self, item):
        target = self.target(item)
        try:
            if item.get("nativeLink"):
                self.command("POST", target + "/value", {"text": "\ue007"})
            else:
                self.command("POST", target + "/click", {})
        except BrowserError as error:
            if error.code not in {"element click intercepted", "element not interactable"}:
                raise
            self.execute("arguments[0].click()", self.element(item))

    def select_new_tab(self, before):
        for handle in self.command("GET", "/window/handles"):
            if handle not in before:
                self.command("POST", "/window", {"handle": handle})
                if self.accept_language and self.responses is None:
                    self.cdp("Network.setExtraHTTPHeaders", headers={"Accept-Language": self.accept_language})
                self.frames = ()
                self.tab = handle
                return True
        return False

    def submit(self, item):
        before = self.command("GET", "/window/handles")
        element = self.element(item)
        endpoint = element_path(element)
        self.execute(
            "const node = arguments[0];" + WATCH_VALIDATION +
            "const state = window[Symbol.for('webvox.reader')]; "
            "state.validation?.controller.abort(); state.validation = validation;", element)
        try:
            if item.get("loginButton") and item.get("inputType") == "button":
                # Um botão ARIA pode responder somente ao clique.
                self.command("POST", endpoint + "/click", {})
            else:
                # Sugestões sobrepostas podem interceptar o clique no botão de busca.
                self.command("POST", endpoint + "/value", {"text": "\ue007"})
        except BrowserError:
            with suppress(BrowserError):
                self._validation_result()
            raise
        message = self._validation_result()
        return None if self.select_new_tab(before) else message

    def _validation_result(self):
        return self.execute(
            "const state = window[Symbol.for('webvox.reader')]; const validation = state?.validation; "
            "if (!validation) return null; delete state.validation; validation.controller.abort(); "
            "return validation.message;")

    def edit(self, item, value):
        if item.get("inputType") == "contenteditable":
            if not self.execute("const [node, value] = arguments;" + WRITE_RICH_TEXT, self.element(item), value):
                raise BrowserError("O navegador não conseguiu atualizar a área de edição.")
            return
        if item.get("inputType") in FORMATTED_INPUTS:
            if not self.execute(
                "const [field, value] = arguments; const previous = field.value; field.value = value; "
                "if (field.value !== value) { field.value = previous; return false; } "
                "for (const type of ['input','change']) field.dispatchEvent(new Event(type, {bubbles:true})); "
                "return true;", self.element(item), value
            ):
                raise BrowserError("Informe o valor no formato aceito pelo campo, como o valor atual.")
            return
        is_file = item.get("inputType") == "file"
        if is_file and (not Path(value).is_absolute() or not Path(value).is_file()):
            raise BrowserError("Informe o caminho absoluto de um arquivo existente.")
        if secret_input(item):
            self._check_secret_field(item, focused=False)
        endpoint = self.target(item)
        if not is_file:
            # Selecionar pelo teclado preserva os eventos de digitação e limpeza.
            self.command("POST", endpoint + "/value", {"text": "\ue009a\ue000\ue003"})
            if secret_input(item) and value:
                # A página pode trocar o controle ou mover o foco ao limpar a seleção.
                self._check_secret_field(item, focused=True)
        if not is_file and (len(value) > 255 or not value.isascii() and any(ord(c) > 0xffff for c in value)):
            self.cdp("Input.insertText", text=value)
        elif value:
            self.command("POST", endpoint + "/value", {"text": value})
        if not is_file:
            self.command("POST", endpoint + "/value", {"text": "\ue004"})

    def _check_secret_field(self, item, *, focused):
        if not self.execute(
            """const [node, type, code, focused] = arguments;
            return node.type === type && !node.readOnly && !node.matches(':disabled, [aria-disabled=true], [aria-readonly=true]') &&
                (!code || node.matches('input[autocomplete~="one-time-code" i]')) &&
                (!focused || node.getRootNode().activeElement === node);""",
            self.element(item), item["inputType"], item.get("oneTimeCode", False), focused,
        ):
            raise BrowserError("O campo protegido mudou. Confira o controle antes de digitar novamente.")

    def select(self, choice):
        self.click(choice)

    def alert(self):
        return self.command("GET", "/alert/text")

    def answer_alert(self, accept):
        action = "accept" if accept else "dismiss"
        self.command("POST", "/alert/" + action, {})

    def authentication_pending(self):
        return self.challenger is not None and self.challenger.waiting()

    def authentication(self):
        return self.challenger.describe()

    def answer_authentication(self, key, username=None, password=None):
        self.challenger.answer(key, username, password)

    def close_authentication(self):
        if self.challenger is not None:
            with suppress(BrowserError):
                self.stop_loading()
            self.challenger.close()
            self.challenger = None

    def close_tab(self, previous):
        self.command("DELETE", "/window")
        self.command("POST", "/window", {"handle": previous})
        self.frames = ()
        self.tab = previous

    def handle(self):
        return self.command("GET", "/window")

    def close(self):
        self.close_authentication()
        if self.responses is not None:
            self.responses.close()
            self.responses = None
        if self.session:
            try:
                self.command("DELETE", "")
            except BrowserError:
                pass
            self.session = None
        self.driver.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
