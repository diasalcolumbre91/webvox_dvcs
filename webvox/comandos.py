"""Comandos da janela de leitura e seleção do catálogo de sons."""

from functools import partial
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from apresentacao import MENU_OPTIONS
from carregamento import PageTransfer
from controles import (
    DEFAULT_SEARCH, GOOGLE_HOSTS, address_or_search, awaits_toggle_choice, editable_form_toggle, form_button_action,
    form_notices, inline_input, is_address, multiline_input, page_address,
)
from leitura import CONTROLS
from preferencias import reading_margin
from midia import MEDIA_KEYS
from sessao import location
from transporte import BROWSER_PROMPTS, BrowserError


BROWSE_SELECTED = object()
RECAPTCHA_HOSTS = {"www.google.com", "www.recaptcha.net"}
ALT_LETTERS = {
    bytes((0, start + offset)): letter
    for start, row in ((0x10, "qwertyuiop"), (0x1E, "asdfghjkl"), (0x2C, "zxcvbnm"))
    for offset, letter in enumerate(row)
}
QUICK_POSITION_KEYS = {
    b"a": ("annotation", "anotação"), b"d": ("landmark", "marco"), b"o": ("embedded", "objeto incorporado"),
    b"p": ("paragraph", "parágrafo"), b"w": ("spelling", "erro ortográfico"), b"x": ("checkbox", "caixa de seleção"),
    **{str(level).encode(): (f"heading{level}", f"título de nível {level}") for level in range(1, 7)},
}
SHIFTED_DIGITS = dict(zip((b"!", b"@", b"#", b"$", b"%", b"^", b"\xa8"), b"1234566", strict=True))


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
        self.cursor.set_margin(reading_margin(ui.dvcs.sintAmbiente))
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
        self.bookmarks.search_term = ui.dvcs.sintAmbiente("WEBVOX", "TEXTOBUSCADO").casefold()
        self.verification_request = None
        self.form_response = None
        key = ui.dvcs
        self.global_keys = {
            b"q": self.quit, b"l": self.resume,
            b"m": self.sound_profile, key.F1: self.help, key.F2: self.toggle_bell,
            key.F8: ui.dvcs.falaHora, key.CONTROL_F8: ui.dvcs.falaDia,
            key.F4: self.configure,
            key.F12: catalog, b"\x00\x86": catalog, b"\x1b": self.escape,
            b"\x06": self.quit, b"\x17": self.quit,
        }
        self.menu_keys = {
            b"t": self.open, b"n": lambda: self.open(read=False), b"a": self.open_file,
            b"v": self.back, b"r": self.reload, key.F3: self.edit_address,
            b"s": self.open_bookmarks, b"\x13": partial(self.open_bookmarks, manage=True),
            b"p": self.set_preferred,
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
        self.quick_kinds = {
            b"b": ("button", "botão"), b"c": ("select", "lista de seleção"), b"e": ("edit", "campo de edição"),
            b"f": ("form", "formulário"), b"g": ("image", "imagem"), b"h": ("heading", "título"),
        }
        self.page_keys = {
            key.ESQUERDA: lambda: self.presentation.repeat_line(self.cursor.current,
                                                             rapid=self.fast_navigation(key.ESQUERDA)),
            key.TAB: lambda: self.move(-1 if ui.shift_pressed() else 1, CONTROLS),
            key.HOME: self.inspect_item, key.END: lambda: self.edge(True),
            key.PAGEUP: lambda: self.jump(-1), key.PAGEDOWN: lambda: self.jump(1),
            b"\x00\x77": lambda: self.edge(False), b"\x00\x75": lambda: self.edge(True),
            b"\x00\x84": lambda: self.edge(False), b"\x00\x76": lambda: self.edge(True),
            key.ENTER: self.activate, b"v": self.back, b"r": self.reload,
            b"\n": lambda: self.controls.open_external(self.cursor.current),
            b"\x03": lambda: self.exports.copy_link(self.presentation.last_link),
            b"s": self.submit_or_repeat, b"n": self.leave_unmarked, b" ": self.continuous,
            key.CONTROL_F1: self.continuous,
            b"i": self.inspect_item,
            b"t": self.title, key.F3: self.address, key.CONTROL_F5: lambda: self.find(repeat=True),
            key.CONTROL_F4: self.change_voice,
            key.F9: self.review_page, key.CONTROL_F9: self.toggle_text_mode,
            key.F5: self.find, key.F6: lambda: self.ui.write(f"{self.cursor.progress()} por cento lido."),
        }
        if media is not None:
            self.page_keys.update({key: partial(media.request, *action) for key, action in MEDIA_KEYS.items()})

    def dispatch(self, key, *, from_popup=False):
        # Uma nova tecla devolve ao usuário o controle da leitura.
        self.form_response = None
        pressed = key
        if len(key) == 1:
            key = key.lower()
        if self.session.loading_input():
            pending = self.session.navigation
            if pending and pending.mode in {"cancel_link", "cancel_download"}:
                return None
            if key == self.ui.dvcs.ESC:
                return self.confirm_cancel_load()
            transfer = self.session.transfer()
            if transfer is not None:
                if key == b" ":
                    transfer.clicks = not transfer.clicks
                    self.presentation.player.loading_beep()
                else:
                    self.ui.write_page(transfer.report())
                return None
            if key not in (b"q", b"\x06", b"\x17"):
                self.ui.write("0")
                return None
        if (not self.reading and not from_popup and self.session.navigation is None
                and len(pressed) == 1 and 32 <= pressed[0] < 127):
            self.ui.echo_option(pressed)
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
        if self.reading:
            if key in self.quick_kinds:
                kind, label = self.quick_kinds[key]
                quick = kind if kind == "heading" else None
                return self.move(self.quick_direction(pressed, key), {kind}, label, quick=quick)
            shifted = SHIFTED_DIGITS.get(key)
            shortcut = bytes((shifted,)) if shifted is not None else key
            if shortcut in QUICK_POSITION_KEYS:
                quick, label = QUICK_POSITION_KEYS[shortcut]
                return self.move(-1 if shifted is not None else self.quick_direction(pressed, key), label=label, quick=quick)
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

    def quick_direction(self, pressed, key):
        if self.ui.shift_pressed() or (pressed != key and not self.ui.caps_lock()):
            return -1
        return 1

    def fast_navigation(self, key):
        return (self.reading and (key in self.arrows or key == self.ui.dvcs.ESQUERDA)
                and self.presentation.player.mode in {"normal", "resumido"} and not self.session.loading_input())

    def open(self, address=None, read=True):
        prompted = address is None
        if prompted:
            address = self._prompt_address()
            if address is BROWSE_SELECTED:
                address = self.bookmarks.browse()
                read = True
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
            action = partial(self.session.browser.navigate, url)
            self._start_loading(action, "read" if read else "silent", url if prompted and network else "")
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

    def _start_loading(self, action, mode, address):
        transfer = None
        if address and address.lower().startswith(("http://", "https://")):
            transfer = PageTransfer(address, self.presentation.player.settings.loading_click)
            action = partial(action, transfer=transfer)
        self.session.start_navigation(action, mode, transfer=transfer)

    def field_after_move(self):
        key = self.ui.pending_key
        if key in self.arrows:
            target = self.cursor.peek(*self.arrows[key])
        elif key == self.ui.dvcs.TAB:
            target = self.cursor.peek(-1 if self.ui.shift_pressed() else 1, CONTROLS)
        else:
            return None
        if target and inline_input(target):
            return target["key"], "one-time-code" if target.get("oneTimeCode") else target["inputType"]
        return None

    def announce_form_response(self):
        if self.form_response is None:
            return False
        origin, previous, deadline = self.form_response
        page = self.cursor.page
        if not self.reading or location(page) != origin or monotonic() >= deadline or self.ui.waiting():
            self.form_response = None
            return False
        notice = next((text for text in form_notices(page) if text not in previous), None)
        if not notice:
            return False
        self.form_response = None
        self.ui.write_page("Aviso da página. " + notice)
        return True

    def finish_navigation(self):
        request = self.session.navigation
        mode, transfer = request.mode, request.transfer
        buffered = mode == "edit" and self.ui.field_keys_waiting() is True
        expected = self.field_after_move() if buffered else None
        try:
            mode, navigated, outcome = self.session.finish_navigation()
        except BrowserError as error:
            self.form_response = None
            if mode in {"edit", "select"}:
                self.ui.discard_field_keys()
            if error.code not in BROWSER_PROMPTS and mode in {"read", "silent", "link", "verification"}:
                self.presentation.notice("load_error", "Não foi possível abrir a página.", interruptible=True)
            raise
        if navigated:
            self.form_response = None
        if mode in {"edit", "select"}:
            self.controls.confirm_update(outcome)
            if navigated or self.cursor.current["key"] != request.origin.position[0]["key"]:
                self.ui.discard_field_keys()
            elif buffered and expected != self.field_after_move():
                # O site pode ter removido o próximo campo ao validar o anterior.
                # Não interprete uma senha antecipada como comandos da janela.
                self.ui.discard_field_keys()
                self.ui.write("O próximo campo mudou. Confira a página antes de digitar novamente.")
            if not navigated:
                if mode == "select" and self.reading:
                    self.repeat()
                return
        if mode == "cancel_download":
            return
        if mode == "cancel_link":
            self.presentation.notice("ftp_interrupted", "Recepção interrompida.")
            if self.reading:
                return self.repeat()
            return
        if self.report_http_error():
            return
        if mode == "verification" and navigated:
            return self.present_verification_control()
        if self.files and self.session.download_started:
            self.session.download = self.files.inbox.current
            if self.session.download is not None:
                self.session.download.clicks = transfer.clicks if transfer else self.presentation.player.settings.loading_click
            self.ui.trace("download_started")
            return
        if self.files and (mode in {"read", "silent"} or mode in {"activate", "link"} and navigated):
            if self.files.offer_page(self.cursor.page, self.session):
                return
        if mode == "activate" and isinstance(outcome, str) and outcome:
            self.form_response = None
            self.ui.write("O navegador pediu uma correção. " + outcome)
            return
        if mode == "read" or (mode in {"activate", "edit", "select", "link", "reset"}
                              and self.reading and navigated):
            return self.resume()
        if mode == "reset" and self.reading:
            self.finish_reset(outcome)
        if mode == "activate" and self.announce_form_response():
            return
        if mode == "activate" and self.form_response and self.cursor.current.get("loginButton"):
            self.ui.write_page("Botão acionado. Aguarde a resposta da página.")
            return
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
            self.ui.write("O Google recebeu a pesquisa e pediu uma verificação. "
                          "Pressione Ctrl+Page Up e Enter para abrir o quadro reCAPTCHA no Webvox.")
            return True
        self.presentation.notice("http_error", "Página não foi trazida.", interruptible=True)
        self.presentation.notice("http_reply", "Mensagem do servidor.", interruptible=True)
        if status == 403:
            self.ui.write(f"O servidor de {host} recusou o acesso. Erro HTTP 403.")
        else:
            self.ui.write(f"O servidor de {host} respondeu com erro HTTP {status}.")
        return True

    def confirm_cancel_load(self):
        played = self.presentation.player.notice("cancel_loading")
        if self.ui.confirm("Cancelar o carregamento? S confirma e N continua.", speak=not played):
            if self.session.interrupt_load():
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
            else:
                if item["kind"] != "toggle":
                    continue
                hint = ("Pressione Enter para ativar a caixa de verificação. "
                        "Se for necessário um desafio adicional, use V, Ctrl+Page Up e Enter.")
            self.cursor.index = index
            self.presentation.announce(item)
            if not challenge:
                self.ui.write(hint)
            return None
        return self.resume()

    def set_preferred(self):
        if self.bookmarks.set_preferred(self.cursor.page):
            self.last_query = ""

    def _prompt_address(self):
        while True:
            value = self.ui.edit("Endereço HTTP ou HTTPS, ou caminho absoluto de um arquivo HTML.",
                                 self.last_query or self.bookmarks.preferred(), down=lambda: BROWSE_SELECTED,
                                 announcement=partial(self.presentation.player.notice, "address", interruptible=True))
            if value is BROWSE_SELECTED:
                return value
            if not value or not value.strip():
                self.presentation.notice("cancel", "Abertura cancelada.", interruptible=True)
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

    def open_bookmarks(self, *, manage=False):
        return self.bookmarks.open(self.cursor.page, self.open, manage=manage)

    def returning_to_catalog(self):
        return self.bookmarks.resume_pending is True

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
        played = self.presentation.player.notice("menu_choice", interruptible=True)
        if not self.ui.waiting():
            self.ui.write("Menu do Webvox." if played else "Qual a sua opção?", speak=not played)

    def choose_main_menu(self):
        options = [(key, sound, text) for key, sound, text in MENU_OPTIONS
                   if key in self.menu_keys or key in self.global_keys]
        notices = self.presentation.player.library.notices
        chosen = self.ui.popup("Menu do Webvox", [(text, notices.get(sound)) for _, sound, text in options])
        if chosen is not None:
            return self.dispatch(options[chosen][0], from_popup=True)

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
        self.cursor.set_margin(reading_margin(self.ui.dvcs.sintAmbiente))

    def change_voice(self):
        profile = self.ui.change_voice()
        if profile == "original":
            self.presentation.notice("voice_original", "Lendo com a síntese original.", interruptible=True)
        elif profile == "alternative":
            self.presentation.notice("voice_alternative", "Lendo com a síntese alternativa.", interruptible=True)

    def escape(self):
        if self.reading:
            self.reading = False
            if self.session.navigation is not None:
                self.session.navigation.mode = "silent"
        else:
            played = self.presentation.player.notice("confirm_exit", interruptible=True)
            if self.ui.confirm("Sair do Webvox? S ou Enter confirma. N ou Escape cancela.", speak=not played):
                return self.quit()
            self.ui.stop_speech()

    def move(self, direction, kinds=None, label=None, continuous=False, rapid=False, *, quick=None):
        target = self.cursor.move(direction, kinds, quick=quick)
        if target:
            self.presentation.announce(target, rapid=rapid)
            if inline_input(target):
                self.activate()
                return False
            if not self.ui.waiting():
                if form_button_action(target, self.cursor.page["url"]):
                    return False
                if continuous and (awaits_toggle_choice(target) or multiline_input(target)):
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
        self.cursor.jump_paragraphs(direction)
        self.read_destination()

    def read_destination(self):
        self.repeat()
        if inline_input(self.cursor.current):
            self.activate()

    def inspect_item(self):
        self.presentation.notice("inspect_spell", "Use as setas para soletrar. Escape volta à leitura.")
        key = self.ui.dvcs
        while True:
            item = self.cursor.current
            markup = dict.fromkeys(tag for tag in (item.get("htmlTag"), *item["tags"]) if tag)
            self.presentation.notice("inspect_type", "Tipo de controle.")
            self.ui.write(", ".join(markup) or item["kind"])
            text, destination = item["text"], item.get("href")
            if destination and destination != text:
                text = f"{text}. {destination}"
            exit_key = self.ui.inspect_text(text)
            if exit_key == key.CIMA:
                self.cursor.move(-1)
            elif exit_key == key.BAIXO:
                self.cursor.move(1)
            else:
                return

    def review_page(self):
        self.ui.review_screen(self.cursor.review_lines())
        return self.continuous()

    def repeat(self, *, rapid=False):
        self.presentation.announce(self.cursor.current, rapid=rapid)

    def access_key(self, letter):
        if self.cursor.go_to_access_key(letter) is None:
            self.ui.write(f"Nenhum elo usa Alt mais {letter.upper()} nesta página.")
            return
        self.presentation.access_confirmation()
        if not self.ui.waiting():
            self.repeat()

    def submit_or_repeat(self):
        item = self.cursor.current
        if editable_form_toggle(item):
            return self.activate(checked=True)
        if form_button_action(item, self.cursor.page["url"]):
            return self.activate()
        return self.repeat()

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

    def activate(self, *, mode=None, checked=None):
        item = self.cursor.current
        form_action = form_button_action(item, self.cursor.page["url"])
        if (checked is not None or form_action or item["kind"] in {"edit", "select"}) and self.session.navigation is not None:
            self.ui.write("A página ainda está carregando.")
            return None
        if self.cursor.current["kind"] == "title" and self.google_verification():
            self.verification_request = self.cursor.page["document"]
            result = self.open_verification_when_ready()
            if self.verification_request is not None:
                self.ui.write("Aguarde o quadro de verificação carregar.")
            return result
        if form_action == "reset":
            return self.reset_form()
        self.session.discard_observation()
        before = self.session.save()
        options = {"checked": checked} if checked is not None else {}
        if self.session.worker is not None:
            mode = mode or (item["kind"] if item["kind"] in {"link", "edit", "select"} else "activate")
            address = item.get("href") if mode == "link" else None
            submit = partial(self._start_loading, mode=mode, address=address)
            result = self.controls.activate(item, submit, **options)
        else:
            result = self.controls.activate(self.cursor.current, **options)
        if form_action == "submit" and result:
            page = self.cursor.page
            self.form_response = (location(page), frozenset(form_notices(page)), monotonic() + 30)
            self.presentation.notice("form_submitting", "Submetendo formulário.", interruptible=True)
        if result == "loading":
            if mode == "link":
                self.presentation.notice("loading", "Trazendo página.", interruptible=True)
            return result
        if result and self.session.refresh_after_action(before):
            if before.location != location(self.cursor.page):
                self.ui.pending_key = None
                if mode == "verification":
                    return self.present_verification_control()
                return self.resume()
            if item["kind"] != "edit" and not self.announce_form_response():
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
        address = self.cursor.page["url"]
        self.ui.write(address)
        self.ui.inspect_text(address)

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
            self.bookmarks.search_term = term.casefold()
        search_term = self.bookmarks.search_term
        if not search_term:
            self.ui.write("Use F5 para informar o texto a buscar.")
            return
        items = self.cursor.page["items"]
        for index in range(self.cursor.index + repeat, len(items)):
            if search_term in items[index]["text"].casefold():
                self.cursor.index = index
                self.cursor.focus_term(search_term)
                self.read_destination()
                return
        self.presentation.notice("find_missing", "Texto não encontrado a partir desta posição.", interruptible=True)

    def sound_profile(self):
        self.ui.write("Perfil sonoro " + self.presentation.player.next_profile() + ".")

    def toggle_text_mode(self):
        self.ui.write("Perfil sonoro " + self.presentation.player.toggle_text_profile() + ".")

    def toggle_bell(self):
        self.presentation.bell_links = not self.presentation.bell_links
        state = "ativado" if self.presentation.bell_links else "desativado"
        self.ui.write(f"Sinal de elos {state}.")

    @staticmethod
    def continuous():
        return "continuous"

    @staticmethod
    def quit():
        return "quit"
