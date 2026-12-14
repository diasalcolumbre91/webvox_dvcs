"""Ciclo de teclado e catálogo de sons da janela DVCS."""

import time

from sessao import location
from transporte import BROWSER_PROMPTS, BrowserError


REFRESH_INTERVAL = 0.65
REFRESH_QUIET_PERIOD = 0.045
MAX_REFRESH_DEFERRAL = 0.20


class SoundCatalog:
    def __init__(self, ui, player):
        self.ui = ui
        self.player = player

    def __call__(self):
        files = self.player.library.files
        labels = [self.player.library.relative(path).removeprefix("som/") for path in files]
        index = 0

        def jump(current):
            number = self.ui.edit(f"Número do som de 1 a {len(files)}.")
            return int(number) - 1 if number and number.isdecimal() and 1 <= int(number) <= len(files) else current

        self.ui.write("Catálogo de sons originais. G vai direto ao número do som.")
        while (index := self.ui.choose("Sons originais", labels, index, number=jump)) is not None:
            if not self.player.play(files[index], "catalog", interruptible=True):
                self.ui.write("O Windows não conseguiu tocar este som.")


class ReadingWindow:
    def __init__(self, ui, commands, presentation, session, batch=None, files=None, media=None):
        self.ui = ui
        self.commands = commands
        self.presentation = presentation
        self.session = session
        self.batch = batch
        self.files = files
        self.media = media
        self.continuous = False
        self.next_line = 0
        self.next_refresh = 0
        self.refresh_after_keys = 0
        self.refresh_deadline = None
        self.next_loading_click = 0
        self.menu_pending = False

    def run(self, address):
        if address:
            self.set_reading_mode(self.attempt(lambda: self.commands.open(address)))
        if not self.commands.reading and self.session.navigation is None and not self.menu_pending:
            self.commands.menu()
        pending_authentication = getattr(self.session.browser, "authentication_pending", lambda: False)
        # Avisos de foco e códigos estendidos recebidos diretamente pelo DVCS
        # não devem interromper a leitura nem a operação em curso.
        ignored_keys = (b"\xde", b"\xdf", self.ui.dvcs.F11, b"\x00\x85")
        while True:
            if pending_authentication() is True:
                self.presentation.interrupt_audio()
                self.ui.stop_speech()
                self.attempt(lambda: self.authenticate(self.session.browser))
                continue
            saving = self.session.saving_field() is True
            if (self.session.loading_input() is True or saving) and self.session.navigation_ready():
                self.finish_navigation()
                continue
            if (self.menu_pending and self.commands.returning_to_catalog() is True
                    and self.session.downloading() is not True):
                # Mesmo uma segunda tecla já enfileirada pertence ao índice, não ao menu principal.
                self.menu_pending = False
                self.set_reading_mode(self.attempt(self.commands.open_bookmarks))
                continue
            self.ui.navigation_keys = self.commands.reading
            if saving and self.ui.pending_key is not None:
                key = self.ui.key_while_saving()
                if key is None:
                    self.ui.wait_input(2)
                    continue
            else:
                key = self.ui.key(blocking=False)
            now = time.monotonic()
            if key in ignored_keys:
                continue
            if key is not None:
                rapid = self.commands.fast_navigation(key) is True
                if rapid:
                    self.refresh_after_keys = now + REFRESH_QUIET_PERIOD
                else:
                    self.presentation.interrupt_audio()
                    self.ui.stop_speech()
                was_continuous = self.continuous
                self.continuous = False
                if was_continuous:
                    self.ui.trace("reading_interrupted", item=self.session.cursor.current["id"],
                                  text=self.session.cursor.current["text"], index=self.session.cursor.index)
                if was_continuous and key in (b" ", self.ui.dvcs.CONTROL_F1):
                    continue
                result = self.attempt(lambda: self.commands.dispatch(key))
                if result == "quit":
                    break
                self.set_reading_mode(result)
                # As teclas podem chegar ainda durante o aviso da anterior.
                # Nesse caso o laço nunca passa pelo ramo sem tecla.
                if rapid and self.refresh_due(now):
                    self.attempt(self.refresh)
            elif self.session.navigation_ready() is True:
                self.finish_navigation()
            elif self.ui.speak_navigation_text(now) is True:
                continue
            elif self.files and self.session.download is not None and self.session.download.finished is True:
                self.session.download = None
                self.files.poll()
            elif self.menu_pending and self.session.downloading() is not True and not self.ui.speaking():
                self.menu_pending = False
                self.commands.menu()
            elif self.refresh_due(now):
                self.attempt(self.refresh)
            elif self.continuous and now >= self.next_line and not self.ui.speaking():
                if self.ui.waiting() is True:
                    continue
                self.ui.navigation_keys = False
                self.continuous = self.commands.move(1, continuous=True)
                self.next_line = self.ui.deadline()
            else:
                if self.session.loading_page() is True:
                    transfer = self.session.transfer()
                    if transfer is not None:
                        if transfer.click_due(now):
                            self.presentation.loading_click(True)
                    elif now >= self.next_loading_click:
                        self.presentation.loading_click()
                        self.next_loading_click = now + 0.35
                if self.batch:
                    self.batch.poll()
                if self.files:
                    self.files.poll()
                if self.media:
                    self.media.poll()
                # Chamadas do DVCS podem ter transferido a mensagem do Windows para seu buffer.
                if self.ui.waiting() is not True:
                    self.ui.wait_input(2 if now < self.refresh_after_keys else 10)
        self.presentation.notice("exit", "Acesso à Web terminado.")

    def set_reading_mode(self, result):
        # Aguarde a resposta da opção anterior. Outra tecla substitui os avisos pendentes.
        self.menu_pending = not self.commands.reading and self.session.navigation is None
        self.continuous = result == "continuous"
        self.next_line = self.ui.deadline()
        if result == "loading":
            self.next_loading_click = 0
            self.refresh_deadline = None

    def finish_navigation(self):
        self.presentation.interrupt_audio()
        self.set_reading_mode(self.attempt(self.commands.finish_navigation))

    def refresh_due(self, now):
        if self.session.navigation is not None or not self.session.cursor.page:
            return False
        if now < self.next_refresh and not self.session.observation_ready():
            return False
        if now >= self.refresh_after_keys:
            return True
        # As setas usam o mapa em memória. Dê prioridade à rajada sem deixar o mapa
        # antigo indefinidamente quando uma tecla fica pressionada.
        if self.refresh_deadline is None:
            self.refresh_deadline = now + MAX_REFRESH_DEFERRAL
            self.ui.trace("snapshot_deferred")
        return now >= self.refresh_deadline

    def refresh(self):
        now = time.monotonic()
        self.next_refresh = now + (0.15 if self.session.downloading() is True else REFRESH_INTERVAL)
        self.refresh_deadline = None
        before = self.session.cursor.page
        updated = self.session.observe()
        if self.session.recovery or self.session.observation_delayed is True:
            self.next_refresh = now + 0.08
        if updated is True and (result := self.commands.open_verification_when_ready()) is not None:
            self.set_reading_mode(result)
            return
        if location(before) != location(self.session.cursor.page):
            if self.session.restored is True:
                if not self.continuous and self.commands.reading and not self.ui.waiting():
                    self.ui.write("Navegador recuperado. Confira os campos antes de enviar."
                                  if self.session.cursor.page.get("positions", {}).get("edit")
                                  else "Navegador recuperado.")
                return
            self.ui.stop_speech()
            self.set_reading_mode(None)
            if not self.commands.report_http_error() and self.commands.reading:
                self.set_reading_mode(self.commands.resume())
        elif updated is True and not self.continuous:
            self.commands.announce_form_response()

    def attempt(self, command):
        self.ui.navigation_keys = False
        try:
            return command()
        except BrowserError as error:
            # Não avance por Enter ou seta se o navegador rejeitou o valor do campo.
            self.ui.pending_key = None
            if error.code in BROWSER_PROMPTS:
                browser = self.session.browser
                try:
                    if error.code == "authentication required":
                        self.authenticate(browser)
                    else:
                        answer = self.ui.confirm("Diálogo da página. " + browser.alert() +
                                                 " S confirma e N cancela.")
                        browser.answer_alert(answer)
                    if self.session.resume_after_dialog() is True:
                        return "loading"
                    if self.session.worker is not None or error.code == "authentication required":
                        self.next_refresh = 0
                    else:
                        self.session.refresh(observe_navigation=True)
                    return None
                except BrowserError as alert_error:
                    self.session.cancel_navigation()
                    error = alert_error
            self.ui.write("Navegador: " + str(error))
            return None

    def authenticate(self, browser):
        request = browser.authentication()
        self.presentation.notice("http_authentication_rejected" if request["rejected"] else "http_authentication",
                                 "Autenticação não foi aceita." if request["rejected"] else
                                 "O servidor solicitou autenticação.")
        origin = request["origin"]
        self.ui.write(("Autenticação para o proxy " if request.get("proxy") else "Autenticação para ") + origin)
        if origin.startswith("http://"):
            self.ui.write("A conexão usa HTTP sem criptografia.")
        self.presentation.player.notice("http_account")
        account = self.ui.edit("Conta. Enter confirma e Escape cancela.")
        password = None
        if account:
            self.presentation.player.notice("http_password")
            password = self.ui.password()
        if password:
            browser.answer_authentication(request["id"], account, password)
        else:
            browser.answer_authentication(request["id"])
            self.presentation.notice("cancel", "Autenticação cancelada.")
