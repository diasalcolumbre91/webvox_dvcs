"""Comandos da janela de leitura e seleção do catálogo de sons."""

from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from apresentacao import MENU_OPTIONS
from controles import (
    DEFAULT_SEARCH, address_or_search, awaits_toggle_choice, editable_form_toggle, inline_input, is_address, page_address,
    reset_button, submit_button,
)
from leitura import CONTROLS
from midia import MEDIA_KEYS
from sessao import location
from transporte import BROWSER_PROMPTS, BrowserError


GOOGLE_HOSTS = {"google.com", "www.google.com", "google.com.br", "www.google.com.br"}
RECAPTCHA_HOSTS = {"www.google.com", "www.recaptcha.net"}
GOOGLE_SEARCH_BUTTONS = {"pesquisa google", "google search"}
ALT_LETTERS = {
    bytes((0, start + offset)): letter
    for start, row in ((0x10, "qwertyuiop"), (0x1E, "asdfghjkl"), (0x2C, "zxcvbnm"))
    for offset, letter in enumerate(row)
}


def recaptcha_frame(address):
    url = urlsplit(address)
    if url.scheme == "https" and url.hostname in RECAPTCHA_HOSTS:
        for service in ("/recaptcha/api2/", "/recaptcha/enterprise/"):
            if url.path in (service + "anchor", service + "bframe"):
                return url.path[len(service):]
    return None


class NavigationCommands:
    def __init__(self, ui, session, controls, presentation, catalog, bookmarks, exports, resources=None, mail=None,
                 search_provider=DEFAULT_SEARCH, batch=None, files=None, media=None):
        self.ui = ui
        self.session = session
        self.cursor = session.cursor
        self.controls = controls
        self.presentation = presentation
        self.catalog = catalog
        self.bookmarks = bookmarks
        self.exports = exports
        self.resources = resources
        self.files = files
        self.last_query = ""
        self.search_provider = search_provider
        self.reading = False
        self.search_term = ""
        self.verification_request = None
        key = ui.dvcs
        self.global_keys = {
            b"q": self.quit, b"l": self.resume,
            b"m": self.sound_profile, key.F1: self.help, key.F2: self.toggle_bell,
            key.F8: ui.dvcs.falaHora, key.CONTROL_F8: ui.dvcs.falaDia,
            key.F4: self.configure, key.F11: self.show_browser, b"\x00\x85": self.show_browser,
            key.F12: catalog, b"\x00\x86": catalog, b"\x1b": self.escape,
            b"\x06": self.quit, b"\x17": self.quit,
        }
        self.menu_keys = {
            b"t": self.open, b"n": lambda: self.open(read=False), b"a": self.open_file,
            b"v": self.back, b"r": self.reload, key.F3: self.edit_address,
            b"s": self.open_bookmarks,
            b"p": lambda: self.bookmarks.set_preferred(self.cursor.page),
            b"g": lambda: self.exports.save(self.cursor.page),
            b"o": lambda: self.exports.save(self.cursor.page, original=True),
            b"x": lambda: self.exports.copy(self.cursor.page),
            b"h": lambda: self.exports.edit(self.cursor.page),
            b"c": self.configure,
        }
        if mail:
            self.menu_keys[b"e"] = lambda: mail.share(self.cursor.page)
        if batch:
            self.menu_keys[b"b"] = batch
        self.arrows = {
            key.CIMA: (-1, None), key.BAIXO: (1, None), b"\x00\x71": (-1, None), b"\x00\x72": (1, None),
            key.BACKSPACE: (-1, CONTROLS), key.DIREITA: (1, CONTROLS),
        }
        self.page_keys = {
            key.ESQUERDA: lambda: self.repeat(rapid=self.fast_navigation(key.ESQUERDA)),
            key.TAB: lambda: self.move(-1 if ui.shift_pressed() else 1, CONTROLS),
            key.HOME: lambda: self.edge(False), key.END: lambda: self.edge(True),
            key.PAGEUP: lambda: self.jump(-1), key.PAGEDOWN: lambda: self.jump(1),
            b"\x00\x77": lambda: self.edge(False), b"\x00\x75": lambda: self.edge(True),
            b"\x00\x84": lambda: self.edge(False), b"\x00\x76": lambda: self.edge(True),
            key.ENTER: self.activate, b"v": self.back, b"r": self.reload,
            b"\n": lambda: self.controls.open_external(self.cursor.current),
            b"\x03": lambda: self.exports.copy_link(self.presentation.last_link),
            b"s": self.submit_or_repeat, b"n": self.leave_unmarked, b" ": self.continuous,
            key.CONTROL_F1: self.continuous,
            b"f": lambda: self.move(1, {"form"}, "formulário"),
            b"e": lambda: self.move(1, {"edit"}, "campo de edição"),
            b"b": lambda: self.move(1, {"button"}, "botão"),
            b"h": lambda: self.move(1, {"heading"}, "título"),
            b"i": self.inspect_item,
            b"t": self.title, key.F3: self.address, key.CONTROL_F5: lambda: self.find(repeat=True),
            key.CONTROL_F4: self.change_voice,
            key.CONTROL_F9: self.toggle_text_mode,
            key.F5: self.find, key.F6: lambda: self.ui.write(f"{self.cursor.progress()} por cento lido."),
        }
        if media is not None:
            self.page_keys.update({key: partial(media.request, *action) for key, action in MEDIA_KEYS.items()})

    def dispatch(self, key):
        if len(key) == 1:
            key = key.lower()
        if self.session.loading_link() and key not in (b"q", b"\x06", b"\x17"):
            if key == self.ui.dvcs.ESC and self.session.navigation.mode == "link":
                return self.confirm_cancel_link()
            self.ui.write("0")
            return None
        action = self.global_keys.get(key)
        if action is not None:
            return action()
        if not self.reading and key in (self.ui.dvcs.CIMA, self.ui.dvcs.BAIXO, b"\x00\x71", b"\x00\x72"):
            return self.choose_main_menu()
        if self.session.navigation is not None and key in (b"v", b"r", self.ui.dvcs.ENTER):
            self.ui.write("A página ainda está carregando.")
            return None
        if not self.reading and (action := self.menu_keys.get(key)) is not None:
            return action()
        if self.reading and key in ALT_LETTERS:
            return self.access_key(ALT_LETTERS[key])
        action = self.page_keys.get(key)
        if key in self.arrows:
            if self.reading:
                return self.move(*self.arrows[key], rapid=self.fast_navigation(key))
            self.ui.write("Use T para abrir uma página ou L para voltar à leitura.")
            return None
        if action is not None and self.reading:
            return action()
        if action is not None:
            self.ui.write("Use T para abrir uma página ou L para voltar à leitura.")
            return None
        # O DVCS pode sinalizar ganho ou perda de foco como byte de controle.
        if len(key) == 1 and 32 <= key[0] < 127:
            if self.reading:
                self.presentation.notice("invalid", "Comando inválido. F1 abre a ajuda.", interruptible=True)
            else:
                self.presentation.notice("menu_invalid", "Opção inválida. F1 abre a ajuda.", interruptible=True)
        return None

    def fast_navigation(self, key):
        return (self.reading and (key in self.arrows or key == self.ui.dvcs.ESQUERDA)
                and self.presentation.player.mode in {"normal", "resumido"} and not self.session.loading_link())

    def open(self, address=None, read=True):
        if address is None:
            address = self._prompt_address()
            if address is None:
                return
        if self.resources and self.resources.handle(address):
            return
        url = page_address(address)
        try:
            scheme = urlsplit(url).scheme
        except ValueError:
            self.ui.write("O endereço informado é inválido.")
            return
        network = scheme in {"http", "https"}
        if not network and scheme != "file":
            self.presentation.notice("unsupported_protocol", "Este programa só aceita páginas HTTP ou FTP.")
            self.ui.write("Use HTTP, HTTPS, FTP ou um arquivo local.", speak=False)
            return
        asynchronous = self.session.worker is not None
        if asynchronous:
            self.session.start_navigation(partial(self.session.browser.navigate, url), "read" if read else "silent")
        if network and not read:
            self.ui.write("Contactando...", speak=False)
        else:
            notice = ("contacting", "Contactando...") if network else ("loading", "Trazendo página.")
            self.presentation.notice(*notice, interruptible=asynchronous)
        if asynchronous:
            return "loading"
        try:
            self.session.open(url)
        except BrowserError as error:
            if error.code not in BROWSER_PROMPTS:
                self.presentation.notice("load_error", "Não foi possível abrir a página.")
            raise
        if self.report_http_error():
            return
        if read:
            return self.resume()

    def finish_navigation(self):
        mode = self.session.navigation.mode
        try:
            mode, navigated, outcome = self.session.finish_navigation()
        except BrowserError as error:
            if error.code not in BROWSER_PROMPTS and mode in {"read", "silent", "link", "verification"}:
                self.presentation.notice("load_error", "Não foi possível abrir a página.", interruptible=True)
            raise
        if mode == "show_browser":
            self.ui.trace("browser_visible")
            if not navigated:
                return
        if mode == "cancel_link":
            self.presentation.notice("ftp_interrupted", "Recepção interrompida.")
            return self.repeat()
        if self.report_http_error():
            return
        if mode == "verification" and navigated:
            return self.present_verification_control()
        if self.files and self.session.download_started:
            self.ui.trace("download_started")
            return
        if self.files and (mode in {"read", "silent"} or mode in {"activate", "link"} and navigated):
            if self.files.offer_page(self.cursor.page, self.session):
                return
        if mode == "activate" and isinstance(outcome, str) and outcome:
            self.ui.write("O navegador pediu uma correção. " + outcome)
            return
        if mode == "read" or (mode in {"activate", "link", "reset", "show_browser"} and self.reading and navigated):
            return self.resume()
        if mode == "reset" and self.reading:
            self.finish_reset(outcome)
        if mode in {"activate", "link"} and self.reading:
            self.repeat()

    def report_http_error(self):
        page = self.cursor.page
        status = page.get("status", 0) or 0
        verification = self.google_verification()
        if status < 400 and not verification:
            return False
        address = urlsplit(page["url"])
        host = address.hostname or page["url"]
        if verification:
            self.reading = True
            if getattr(self.session.browser, "can_read_frames", True) is False:
                instruction = "Pressione F11 para abrir a verificação na janela do navegador e Alt+Tab para voltar."
            else:
                instruction = "Pressione Home e Enter para abrir o quadro reCAPTCHA no Webvox."
            self.ui.write("O Google recebeu a pesquisa e pediu uma verificação. " + instruction)
            return True
        self.presentation.notice("http_error", "Página não foi trazida.", interruptible=True)
        self.presentation.notice("http_reply", "Mensagem do servidor.", interruptible=True)
        if status == 403:
            self.ui.write(f"O servidor de {host} recusou o acesso. Erro HTTP 403.")
        else:
            self.ui.write(f"O servidor de {host} respondeu com erro HTTP {status}.")
        if not self.reading:
            self.menu()
        return True

    def confirm_cancel_link(self):
        self.presentation.player.notice("cancel_loading")
        if self.ui.confirm("Cancelar o carregamento? S confirma e N continua."):
            if self.session.interrupt_link():
                return "loading"
        return None

    def google_verification(self):
        page = self.cursor.page
        if not page:
            return False
        address = urlsplit(page["url"])
        return address.hostname in GOOGLE_HOSTS and address.path.startswith("/sorry/")

    def open_verification_when_ready(self):
        if self.verification_request is None:
            return None
        page = self.cursor.page
        if page["document"] != self.verification_request or not self.google_verification():
            self.verification_request = None
            return None
        frames = {recaptcha_frame(item["href"]): index for index, item in enumerate(page["items"])
                  if item["kind"] == "frame" and item.get("href")}
        index = frames.get("bframe", frames.get("anchor"))
        if index is None:
            return None
        self.verification_request = None
        self.cursor.index = index
        return self.activate(mode="verification")

    def present_verification_control(self):
        challenge = recaptcha_frame(self.cursor.page["url"]) == "bframe"
        for index, item in enumerate(self.cursor.page["items"]):
            if item.get("disabled"):
                continue
            if challenge:
                if item["kind"] != "button" or item.get("htmlId") != "recaptcha-audio-button":
                    continue
                hint = "Pressione Enter para abrir a verificação por áudio."
            else:
                if item["kind"] != "toggle":
                    continue
                hint = ("Pressione Enter para ativar a caixa de verificação. "
                        "Se for necessário um desafio adicional, use V, Home e Enter.")
            self.cursor.index = index
            self.presentation.announce(item)
            self.ui.write(hint)
            return None
        return self.resume()

    def show_browser(self):
        if self.session.navigation is not None:
            self.ui.write("A página ainda está carregando.")
            return
        self.ui.write("Janela do navegador. Use Alt+Tab para voltar ao Webvox.")
        if self.session.worker is None:
            self.session.browser.show_window()
            return
        self.session.start_navigation(self.session.browser.show_window, "show_browser")

    def _prompt_address(self):
        while True:
            self.presentation.notice("address", "Informe o endereço da página.")
            value = self.ui.edit("Endereço HTTP ou HTTPS, ou caminho absoluto de um arquivo HTML.",
                                 self.last_query or self.bookmarks.preferred(), down=self.bookmark_address)
            if not value or not value.strip():
                self.presentation.notice("cancel", "Abertura cancelada.")
                return None
            value = value.strip()
            if value == "?":
                self.presentation.address_help()
                continue
            try:
                address = address_or_search(value, self.search_provider)
            except ValueError:
                self.ui.write("Confira o endereço do buscador configurado.")
                return None
            if not is_address(value):
                self.last_query = value
            return address

    def bookmark_address(self):
        selected = []
        self.bookmarks.open(self.cursor.page, selected.append)
        return selected[0] if selected else None

    def open_bookmarks(self):
        self.bookmarks.open(self.cursor.page, self.open)
        if self.reading:
            return self.continuous()

    def open_file(self):
        self.presentation.player.notice("local_file")
        answer = self.ui.edit("Informe o caminho do arquivo local.")
        if not answer:
            return
        path = Path(answer.strip()).expanduser()
        if not path.is_file():
            self.presentation.notice("missing_file", "Este arquivo não existe.")
            return
        self.open(path.resolve().as_uri(), read=False)

    def resume(self):
        if self.cursor.page:
            self.reading = True
            self.repeat()
            return self.continuous()
        else:
            self.presentation.notice("no_page", "Use T para abrir uma página.", interruptible=True)

    def menu(self):
        self.reading = False
        if self.session.navigation is not None:
            self.session.navigation.mode = "silent"
        self.presentation.player.notice("menu_choice", interruptible=True)
        if self.ui.waiting():
            return
        self.ui.write("Menu do Webvox. T abre página, L retoma leitura, F1 ajuda, Q sai.")

    def choose_main_menu(self):
        options = [(key, sound, text) for key, sound, text in MENU_OPTIONS
                   if key in self.menu_keys or key in self.global_keys]
        notices = self.presentation.player.library.notices
        chosen = self.ui.popup("Menu do Webvox", [(text, notices.get(sound)) for _, sound, text in options])
        if chosen is not None:
            return self.dispatch(options[chosen][0])

    def help(self):
        if self.reading:
            self.presentation.help()
        else:
            self.presentation.menu_help()

    def configure(self):
        self.presentation.notice("settings_open", "Configuração do Webvox. Use as setas. Escape conclui a edição.")
        recordings = self.presentation.player.library.notices
        if (settings := self.ui.configure_webvox(recordings, current_profile=self.presentation.player.mode)) is not None:
            self.presentation.configure(settings)
            self.presentation.player.configure(settings)
            self.presentation.player.prepare_navigation_sounds()

    def change_voice(self):
        profile = self.ui.change_voice()
        if profile == "original":
            self.presentation.notice("voice_original", "Lendo com a síntese original.", interruptible=True)
        elif profile == "alternative":
            self.presentation.notice("voice_alternative", "Lendo com a síntese alternativa.", interruptible=True)

    def escape(self):
        if self.reading:
            self.menu()
        else:
            self.presentation.player.notice("confirm_exit")
            if self.ui.confirm("Sair do Webvox? S ou Enter confirma. N ou Escape cancela."):
                return self.quit()

    def move(self, direction, kinds=None, label=None, continuous=False, rapid=False):
        target = self.cursor.move(direction, kinds)
        if target:
            if rapid:
                self.presentation.announce(target, rapid=True)
            else:
                self.presentation.announce(target)
            if not self.ui.waiting():
                if direction > 0 and inline_input(target):
                    self.activate()
                    return False
                if submit_button(target) or self.google_search_button(target):
                    self.presentation.submit_prompt(recorded=True)
                    return False
                if reset_button(target):
                    self.presentation.reset_prompt(recorded=True)
                    return False
                if continuous and awaits_toggle_choice(target):
                    return False
            return True
        if continuous:
            return False
        if rapid:
            self.presentation.interrupt_audio()
            self.ui.stop_speech()
        if label:
            self.ui.write(f"Nenhum outro {label} nesta direção.")
        elif kinds:
            self.presentation.notice("no_control", "Nenhum outro elo ou controle nesta direção.", interruptible=True)
        else:
            event = "first" if direction < 0 else "last"
            self.presentation.notice(event, "Início da leitura." if direction < 0 else "Fim da leitura.",
                                     interruptible=True)
        return False

    def edge(self, last):
        event = "last" if last else "first"
        self.presentation.notice(event, "Fim da leitura." if last else "Início da leitura.", interruptible=True)
        self.presentation.announce(self.cursor.edge(last))

    def jump(self, direction):
        self.presentation.announce(self.cursor.jump_paragraphs(direction))

    def inspect_item(self):
        item = self.cursor.current
        markup = [item.get("htmlTag"), *item["tags"]]
        tags = dict.fromkeys(tag for tag in markup if tag)
        self.presentation.notice("inspect_type", "Tipo de controle.")
        self.ui.write(", ".join(tags) or item["kind"])
        self.presentation.notice("inspect_spell", "Use as setas para soletrar. Escape volta à leitura.")
        self.ui.inspect_text(item.get("href") or item["text"])

    def repeat(self, *, rapid=False):
        self.presentation.announce(self.cursor.current, rapid=rapid)

    def access_key(self, letter):
        if self.cursor.go_to_access_key(letter) is None:
            self.ui.write(f"Nenhum elo usa Alt mais {letter.upper()} nesta página.")
            return
        self.presentation.access_confirmation()
        if not self.ui.waiting():
            self.repeat()

    def google_search_button(self, item):
        if (item["kind"] != "button" or item.get("disabled") or item["text"].casefold() not in GOOGLE_SEARCH_BUTTONS
                or not self.cursor.page):
            return False
        address = urlsplit(self.cursor.page["url"])
        return address.hostname in GOOGLE_HOSTS and address.path in {"/", "/search"}

    def submit_or_repeat(self):
        item = self.cursor.current
        if editable_form_toggle(item):
            return self.activate(checked=True)
        submitting = submit_button(item) or self.google_search_button(item)
        resetting = reset_button(item)
        if not (submitting or resetting):
            return self.repeat()
        if self.session.navigation is not None:
            self.ui.write("A página ainda está carregando.")
            return None
        if resetting:
            return self.reset_form()
        result = self.activate(confirmed=True)
        self.presentation.notice("form_submitting", "Submetendo formulário.", interruptible=True)
        return result

    def leave_unmarked(self):
        item = self.cursor.current
        if not editable_form_toggle(item):
            self.presentation.notice("invalid", "Comando inválido. F1 abre a ajuda.", interruptible=True)
        elif item["inputType"] == "checkbox":
            return self.activate(checked=False)

    def reset_form(self):
        action = partial(self.session.browser.reset_form, self.cursor.current)
        if self.session.worker is not None:
            self.session.start_navigation(action, "reset")
            return "loading"
        before = self.session.save()
        form = action()
        self.session.refresh_after_action(before)
        if before.location != location(self.cursor.page):
            return self.resume()
        return self.finish_reset(form)

    def finish_reset(self, form):
        if form is not None:
            for index, item in enumerate(self.cursor.page["items"]):
                if item["kind"] == "form" and item.get("node") == form:
                    self.cursor.index = index
                    break
            self.presentation.notice("form_reset", "Formulário recriado.", interruptible=True)
        self.repeat()

    def activate(self, confirmed=False, *, mode=None, checked=None):
        if checked is not None and self.session.navigation is not None:
            self.ui.write("A página ainda está carregando.")
            return None
        if self.cursor.current["kind"] == "title" and self.google_verification():
            if getattr(self.session.browser, "can_read_frames", True) is False:
                return self.show_browser()
            self.verification_request = self.cursor.page["document"]
            result = self.open_verification_when_ready()
            if self.verification_request is not None:
                self.ui.write("Aguarde o quadro de verificação carregar.")
            return result
        if not confirmed and self.google_search_button(self.cursor.current):
            self.presentation.submit_prompt()
            return None
        self.session.discard_observation()
        before = self.session.save()
        options = {"confirmed": True} if confirmed else {}
        if checked is not None:
            options["checked"] = checked
        if self.session.worker is not None:
            mode = mode or ("link" if self.cursor.current["kind"] == "link" else "activate")
            result = self.controls.activate(self.cursor.current,
                                            lambda action: self.session.start_navigation(action, mode), **options)
            if result == "loading":
                if mode == "link":
                    self.presentation.notice("loading", "Trazendo página.", interruptible=True)
                return result
        else:
            result = self.controls.activate(self.cursor.current, **options)
        if result and self.session.refresh_after_action(before):
            if before.location != location(self.cursor.page):
                if mode == "verification":
                    return self.present_verification_control()
                return self.resume()
            self.repeat()

    def back(self):
        mode = "read" if self.reading else "silent"
        if self.session.back(mode):
            self.presentation.notice("back", "Voltando à página anterior.", interruptible=True)
            if self.session.navigation is not None:
                return "loading"
            if self.reading:
                return self.resume()
        else:
            self.presentation.notice("no_back", "Já está na primeira página.", interruptible=True)

    def reload(self):
        if not self.cursor.page:
            self.presentation.notice("no_reload_page", "Não tenho página na memória.")
            self.ui.write("Use T para abrir uma página.")
            return
        self.session.reload("read" if self.reading else "silent")
        self.presentation.notice("loading", "Recarregando página.", interruptible=True)
        if self.session.navigation is not None:
            return "loading"
        if self.reading:
            return self.resume()

    def address(self):
        self.ui.write(self.cursor.page["url"])

    def title(self):
        self.ui.write(self.cursor.page["items"][0]["text"])

    def edit_address(self):
        if not self.cursor.page:
            self.presentation.notice("no_page", "Use T para abrir uma página.")
            return
        self.presentation.player.notice("edit_address")
        address = self.ui.edit("Editar o endereço da página.", self.cursor.page["url"])
        if address:
            return self.open(address)

    def find(self, repeat=False):
        if not repeat:
            self.presentation.player.notice("find_prompt")
            term = self.ui.edit("Procurar texto na representação da página.")
            if not term:
                return
            self.search_term = term.casefold()
        if not self.search_term:
            self.ui.write("Use F5 para informar o texto a buscar.")
            return
        items = self.cursor.page["items"]
        for index in range(self.cursor.index + repeat, len(items)):
            if self.search_term in items[index]["text"].casefold():
                self.cursor.index = index
                self.repeat()
                return
        self.presentation.notice("find_missing", "Texto não encontrado a partir desta posição.", interruptible=True)

    def sound_profile(self):
        self.ui.write("Perfil sonoro " + self.presentation.player.next_profile() + ".")

    def toggle_text_mode(self):
        self.ui.write("Perfil sonoro " + self.presentation.player.toggle_text_profile() + ".")

    def toggle_bell(self):
        self.presentation.bell_links = not self.presentation.bell_links
        self.ui.write("Sinal de elo ativado." if self.presentation.bell_links else "Sinal de elo desativado.")

    @staticmethod
    def continuous():
        return "continuous"

    @staticmethod
    def quit():
        return "quit"
