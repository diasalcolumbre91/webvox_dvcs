"""Texto e sons associados ao item selecionado."""

from controles import awaits_toggle_choice, multiline_input, submit_button
from voz import AudioSettings


MENU_OPTIONS = (
    (b"t", "WBAJU02", "T traz e lê uma página."),
    (b"l", "WBAJU03", "L retoma a leitura."),
    (b"v", "WBAJU04", "V volta à página anterior."),
    (b"s", "WBAJU05", "S abre os catálogos de páginas selecionadas."),
    (b"a", "WBAJU06", "A carrega um arquivo local."),
    (b"g", "WBAJU07", "G grava o texto da página."),
    (b"o", "WBAJU08", "O grava a fonte da página."),
    (b"x", "WBAJU09A", "X copia o texto da página."),
    (b"c", "WBAJU10", "C configura o Webvox."),
    (b"n", "WBAJU12", "N traz uma página sem ler."),
    (b"r", "WBAJU13", "R recarrega a página."),
    (b"p", "WBAJU14", "P guarda o endereço preferido."),
    (b"e", "WBAJU15", "E envia a página por e-mail."),
    (b"b", "WBAJU16", "B carrega as páginas do Buscador."),
    (b"h", "WBAJU17", "H abre o texto da página no editor."),
)

READING_NOTICES = {"first", "last", "page_end", "no_control", "frames", "on", "off"}


def button_label(text):
    text = text.rstrip(".")
    if text.split(" ", 1)[0].casefold() == "botão":
        return "B" + text[1:] + "."
    return f"Botão {text}."


class Presentation:
    def __init__(self, ui, player, trace, settings=AudioSettings()):
        self.ui = ui
        self.player = player
        self.trace = trace
        self.last_link = ""
        self.configure(settings)

    def configure(self, settings):
        self.bell_links = settings.link_bell
        self.announce_loading = settings.announce_loading

    def address_help(self):
        for event, text in (("address_example", "Digite um endereço da web."),
                            ("address_example_url", "Por exemplo, http://www.nomedaempresa.com.br."),
                            ("address_dosvox", "Para acessar a página do Dosvox, digite"),
                            ("address_dosvox_url", "http://caec.nce.ufrj.br.")):
            self.notice(event, text)
        self.ui.write("O endereço atual do Dosvox é https://intervox.nce.ufrj.br/dosvox.")
        self.ui.write("Digite palavras para pesquisar ou use ftp:// para receber um arquivo.")

    def notice(self, event, text, interruptible=False):
        if event in {"contacting", "loading"} and not self.announce_loading:
            self.ui.write(text, speak=False)
            return
        text_only = self.player.mode == "resumido" and event in READING_NOTICES
        speak = text_only or not self.player.notice(event, interruptible=interruptible)
        if not interruptible or not self.ui.waiting():
            self.ui.write(text, speak=speak)

    def _track_reading(self, item):
        self.trace("reading", kind=item["kind"], text=item["text"], item=item["id"])
        if item["kind"] == "link" and item.get("href"):
            self.last_link = item["href"]

    def repeat_line(self, item, *, rapid=False):
        self._track_reading(item)
        self.interrupt_audio()
        text = button_label(item["text"]) if item["kind"] == "button" else item["text"]
        if rapid:
            self.ui.stop_for_navigation()
            if not self.ui.waiting():
                self.ui.defer_navigation_text(text)
        elif not self.ui.waiting():
            self.ui.write_page(text)

    def announce(self, item, rapid=False):
        self._track_reading(item)
        kind = item["kind"]
        mode = self.player.mode
        available_button = kind == "button" and not (item.get("disabled") or item.get("readOnly"))
        signal = mode == "normal" and self.bell_links
        link_beep = signal and kind == "link"
        form_cue = submit_button(item) and mode in {"normal", "detalhado"}
        button_beep = signal and available_button and not form_cue
        item_tags = [tag for tag in item["tags"] if tag not in {"FORM", "/FORM"}]
        quick = (rapid and kind in {"text", "link", "heading", "image", "button", "frame", "separator"}
                 and self.player.quick_tags(item_tags))
        if rapid and not quick:
            self.interrupt_audio()
            self.ui.stop_speech()
        if quick:
            self.ui.stop_for_navigation()
        if link_beep:
            tags = self.player.tags(item_tags, link_beep=True)
        elif button_beep:
            tags = self.player.tags(item_tags, button_beep=True)
        elif form_cue:
            tags = self.player.tags(["FORM", *item_tags], sequential=True)
        else:
            tags = self.player.tags(item_tags)
        if self.ui.waiting():
            return
        text = item["text"]
        verbal = mode not in {"normal", "resumido"}
        if kind == "end":
            self.notice("page_end", text, interruptible=True)
            return
        if kind in {"form", "form_end"}:
            self.ui.write(text)
            return
        if kind == "frameset":
            self.notice("frames", text, interruptible=True)
            return
        if kind == "heading" and verbal:
            text = "Título. " + text
        elif kind == "link":
            marked = "A HREF" in tags or "AREA HREF" in tags
            if mode not in {"normal", "resumido"} and self.bell_links and not marked:
                self.ui.dvcs.sintBip()
        elif kind == "image" and verbal and "IMG" not in tags:
            text = "Imagem. " + text
        elif kind == "frame" and verbal:
            text = "Quadro. " + text
        elif kind == "edit":
            multiline = multiline_input(item)
            event = "textarea" if multiline else {"password": "password", "file": "file"}.get(item["inputType"], "edit")
            recorded = mode != "resumido" and self.player.notice(event, interruptible=True)
            text += ". Área de texto." if multiline else ". Campo de edição."
            if multiline and not recorded and not (item.get("disabled") or item.get("readOnly")):
                text += " Enter abre o editor."
            if item["value"]:
                text += f" Valor atual: {item['value']}."
        elif kind == "toggle":
            if mode != "resumido":
                self.player.notice("radio" if item["inputType"] == "radio" else "checkbox", interruptible=True)
            if not self.ui.waiting():
                self.ui.write(text)
                self.notice("on" if item["checked"] else "off", "Marcado." if item["checked"] else "Desmarcado.",
                            interruptible=True)
                if awaits_toggle_choice(item) and not self.ui.waiting():
                    checkbox = item["inputType"] == "checkbox"
                    if mode != "resumido":
                        event, prompt = ("keep_checkmark", "Deixa essa marca?") if checkbox else ("select_radio", "Devo ligar?")
                        self.notice(event, prompt, interruptible=True)
                    if not self.ui.waiting():
                        self.ui.write("Enter alterna. S marca e N desmarca." if checkbox else "Enter ou S seleciona.")
            return
        elif kind == "button":
            text = button_label(text)
        elif kind == "select":
            selected = [choice["text"] for choice in item["choices"] if choice["selected"]]
            text = f"{text}. Lista de seleção." + (" Seleção: " + ", ".join(selected) if selected else "")
        if item.get("disabled"):
            text += " Indisponível."
        elif item.get("readOnly"):
            text += " Somente leitura."
        if not self.ui.waiting():
            if link_beep or button_beep:
                self.ui.defer_navigation_text(text, delay=0.065)
            elif quick:
                self.ui.defer_navigation_text(text)
            elif kind == "edit":
                self.ui.write(text)
            else:
                self.ui.write_page(text)

    def loading_click(self):
        if not self.ui.speaking():
            self.player.loading_click()

    def interrupt_audio(self):
        self.player.cancel_async()

    def access_confirmation(self):
        if self.player.mode != "resumido" and not self.player.access_clicks():
            self.notice("ok", "Atalho encontrado.", interruptible=True)

    def help(self):
        self.notice("WVAJUN1", "Comandos")
        self.notice("WVAJUN2", "Cima e baixo percorrem o texto.")
        self.notice("WVAJUN3", "Direita vai ao próximo elo ou controle.")
        self.ui.write("Esquerda repete a fala da linha atual. Shift Tab volta ao controle anterior.")
        self.notice("WVAJUN4", "Espaço inicia ou pausa a leitura contínua.")
        self.notice("WVAJUN5", "Enter ativa o elo ou edita o campo.")
        self.ui.write("Alt mais a letra indicada pelo site localiza o elo correspondente.")
        self.ui.write("Control C copia o endereço do último elo lido.")
        self.ui.write("K reproduz ou pausa a mídia. J volta 10 segundos e ponto avança 10 segundos. "
                      "Mais e menos ajustam o volume. U alterna o mudo. Z liga ou desliga a reprodução automática do vídeo.")
        self.ui.write("Enter ativa botões, inclusive os de enviar e limpar.")
        self.notice("submit", "S envia no botão de envio.")
        self.notice("reset", "S limpa no botão de limpeza.")
        self.ui.write("Enter alterna uma caixa ou seleciona uma opção. S marca a caixa ou seleciona a opção. N desmarca a caixa.")
        self.notice("help_tab", "Tab vai ao próximo elo.")
        self.notice("help_backspace", "Backspace volta ao elo anterior.")
        self.notice("help_paragraphs", "Page Up e Page Down saltam parágrafos.")
        self.notice("help_control_page_up", "Control Page Up vai ao início da página.")
        self.notice("help_control_page_down", "Control Page Down vai ao fim da página.")
        self.ui.write("T lê o título. V volta e R recarrega. F, E, B e H saltam para formulário, campo, botão e título.")
        self.ui.write("1 a 6 saltam para títulos do nível correspondente. G salta para imagem, C para lista de seleção, "
                      "X para caixa de seleção, P para parágrafo, D para marco e O para objeto incorporado. Shift volta.")
        self.ui.write("F2 alterna o sinal dos elos e botões.")
        self.notice("help_inspect", "Home detalha o item atual.")
        self.ui.write("I também detalha. Direita e Esquerda soletram. Cima e Baixo percorrem os itens. Escape volta à leitura.")
        self.notice("help_address", "F3 lê o endereço da página atual.")
        self.ui.write("No detalhe e no endereço, F1 lê a próxima palavra, Control F1 lê a linha, "
                      "e Home e End levam aos limites da linha.")
        self.notice("help_settings", "F4 abre a configuração do Webvox.")
        self.ui.write("Control F4 alterna a voz.")
        self.notice("help_find", "F5 busca e Control F5 busca a próxima ocorrência.")
        self.notice("help_progress", "F6 informa quanto da página foi lido.")
        self.ui.write("F9 revisa um bloco a partir do item atual. Cima e Baixo percorrem as linhas. Espaço lê a linha atual, "
                      "Direita e Esquerda soletram e Escape retoma a leitura.")
        self.notice("help_leave_reading", "Escape retorna ao menu.")
        self.ui.write("M alterna o perfil sonoro. F11 mostra a página no navegador. "
                      "F12 abre o catálogo de sons. Q sai.")

    def menu_help(self):
        self.notice("WBAJU01", "Opções do menu.")
        for _, event, text in MENU_OPTIONS:
            self.notice(event, text)
        self.notice("WBAJU19", "Escape encerra o programa com confirmação.")
        self.ui.write("Use as setas para abrir o menu. F3 edita o endereço carregado. "
                      "F11 mostra o Chrome. F12 abre o catálogo de sons. Q encerra o programa.")
