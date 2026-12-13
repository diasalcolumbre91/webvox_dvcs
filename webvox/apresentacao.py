"""Texto e sons associados ao item selecionado."""

from controles import inline_input, multiline_input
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
    (b"p", "WBAJU14", "P guarda a página inicial e o endereço preferido."),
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

    def start(self):
        recorded = self.player.notice("start")
        self.ui.write("Webvox 7.0", speak=False)
        if not self.ui.waiting():
            # WBINIC contém a identificação. Diga o ponto mesmo com a pontuação desligada.
            self.ui.announce_version("sete ponto zero" if recorded else "Webvox versão sete ponto zero")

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
        text = button_label(item["text"]) if item["kind"] == "button" and self.player.mode != "normal" else item["text"]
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
        link_beep = mode == "normal" and self.bell_links and kind == "link"
        checkbox = kind == "toggle" and item.get("inputType") == "checkbox"
        cue = None
        if mode in {"normal", "detalhado"}:
            if checkbox:
                cue = "boxchecked" if item["checked"] else "boxunchecked"
            elif kind == "button":
                cue = "button"
        item_tags = [tag for tag in item["tags"] if tag not in {"FORM", "/FORM", "INPUT"}]
        editable = kind == "edit" and not item.get("disabled") and not item.get("readOnly")
        multiline = editable and multiline_input(item)
        if editable:
            item_tags.append("INPUT")
            if multiline and mode == "normal":
                item_tags.append("INPUT")
        elif kind == "form":
            item_tags.append("FORM")
        quick = (rapid and kind in {"text", "link", "heading", "image", "button", "frame", "separator"}
                 and self.player.quick_tags(item_tags))
        if rapid:
            if quick:
                self.ui.stop_for_navigation()
            else:
                self.interrupt_audio()
                self.ui.stop_speech()
        tags = self.player.tags(item_tags, link_beep=link_beep)
        if (mode in {"normal", "detalhado"} and inline_input(item) and item["inputType"] != "password"
                and not item.get("value") and not self.ui.waiting()):
            self.player.double_click("empty_field")
        if cue and not self.ui.waiting() and not self.player.notice(cue, interruptible=True):
            cue = None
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
            generic = text.casefold() in {"campo de edição", "campo de texto"}
            if editable and generic and (mode == "detalhado" or (mode == "normal" and "INPUT" in tags)):
                text = ""
            if editable and mode == "detalhado":
                label = "Campo de edição. Tecle Enter para editar." if multiline else "Campo de edição."
                text = f"{text}. {label}" if text else label
            if item.get("value") and item["inputType"] != "password":
                value = item["value"].rstrip(".") + "."
                text = (text.rstrip(".") + ". " if text else "") + value
            if not text:
                return
        elif kind == "toggle":
            if mode != "normal" or not cue:
                state = "Marcado" if item["checked"] else "Desmarcado"
                if not checkbox and mode in {"normal", "detalhado"}:
                    self.player.notice("radio", interruptible=True)
                text = f"{text}. {state}."
        elif kind == "button":
            if mode != "normal" or not cue:
                text = button_label(text)
            elif text.casefold() == "botão" and not item.get("disabled"):
                return
        elif kind == "select":
            selected = [choice["text"] for choice in item["choices"] if choice["selected"]]
            text = f"{text}. Lista de seleção." + (" Seleção: " + ", ".join(selected) if selected else "")
        if item.get("disabled"):
            text += " Indisponível."
        elif item.get("readOnly"):
            text += " Somente leitura."
        if not self.ui.waiting():
            if quick and not (tags or cue or link_beep):
                self.ui.defer_navigation_text(text)
            else:
                self.ui.write_page(text)

    def loading_click(self, enabled=None):
        if not self.ui.speaking():
            self.player.loading_click(enabled)

    def interrupt_audio(self):
        self.player.cancel_async()

    def access_confirmation(self):
        if self.player.mode != "resumido" and not self.player.double_click("access_key"):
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
        self.ui.write("F2 alterna o sinal dos elos.")
        self.notice("help_inspect", "Home detalha o item atual.")
        self.ui.write("I também detalha. Direita e Esquerda soletram. Cima e Baixo percorrem os itens. Escape volta à leitura.")
        self.notice("help_address", "F3 lê o endereço da página atual.")
        self.ui.write("Nos campos de edição, no detalhe e no endereço, F1 lê a próxima palavra, "
                      "Control F1 lê a linha, e Home e End levam aos limites da linha.")
        self.ui.write("Na edição, Control Y limpa a linha. Em áreas de várias linhas, F7 remove a linha atual.")
        self.notice("help_settings", "F4 abre a configuração do Webvox.")
        self.ui.write("Control F4 alterna a voz.")
        self.notice("help_find", "F5 busca e Control F5 busca a próxima ocorrência.")
        self.notice("help_progress", "F6 informa quanto da página foi lido.")
        self.ui.write("F9 revisa um bloco a partir do item atual. Cima e Baixo percorrem as linhas. Espaço lê a linha atual, "
                      "Direita e Esquerda soletram e Escape retoma a leitura.")
        self.notice("help_leave_reading", "Escape retorna ao menu.")
        self.ui.write("M alterna o perfil sonoro. F12 abre o catálogo de sons. Q sai.")

    def menu_help(self):
        self.notice("WBAJU01", "Opções do menu.")
        for key, event, text in MENU_OPTIONS:
            if self.ui.waiting():
                return
            if key != b"h":  # Sequência original de ajuda em webvox.dpr.
                self.notice(event, text)
        if not self.ui.waiting():
            self.notice("WBAJU19", "Escape encerra o programa com confirmação.")
