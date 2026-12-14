"""Ativação de controles e edição usando a janela DVCS."""

from enum import Enum, auto
from functools import partial
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from transporte import BrowserError


DEFAULT_SEARCH = "https://html.duckduckgo.com/html/?kl=br-pt"
GOOGLE_HOSTS = {"google.com", "www.google.com", "google.com.br", "www.google.com.br"}
INLINE_INPUTS = frozenset({"text", "search", "url", "email", "tel", "password", "file", "number", "date",
                           "time", "datetime-local", "month", "week", "color", "range"})


def inline_input(item):
    single = item.get("inputType") in INLINE_INPUTS or item.get("inlineSearch") or item.get("multiline") is False
    return item["kind"] == "edit" and single and not item.get("disabled") and not item.get("readOnly")


def secret_input(item):
    return item.get("inputType") == "password" or item.get("oneTimeCode", False)


def multiline_input(item):
    if item.get("inputType") == "contenteditable":
        return item.get("multiline", True)
    return item.get("inputType") == "textarea" and not item.get("inlineSearch")


def submit_button(item):
    return (item["kind"] == "button" and not item.get("disabled")
            and (item.get("inputType") in {"submit", "image"} or item.get("loginButton", False)))


def form_button_action(item, url):
    if item["kind"] != "button" or item.get("disabled") or item.get("readOnly"):
        return None
    if submit_button(item):
        return "submit"
    if item.get("inputType") == "reset":
        return "reset"
    if item["text"].casefold() in {"pesquisa google", "google search"}:
        address = urlsplit(url)
        if address.hostname in GOOGLE_HOSTS and address.path in {"/", "/search"}:
            return "submit"
    return None


def form_notices(page):
    """Respostas assíncronas ao envio, sem usar valores preenchidos na página."""
    yield from page.get("formAlerts", ())
    if any(page["items"][index].get("oneTimeCode") for index in page.get("positions", {}).get("edit", ())):
        yield "Novo campo de código de verificação."


def editable_form_toggle(item):
    return (item["kind"] == "toggle" and item.get("htmlTag") == "INPUT"
            and item.get("inputType") in {"checkbox", "radio"} and not item.get("disabled") and not item.get("readOnly"))


def awaits_toggle_choice(item):
    return editable_form_toggle(item) and (item["inputType"] == "checkbox" or not item["checked"])


def page_address(value):
    value = value.strip()
    if value.lower().startswith("mailto:"):
        return value
    candidate = Path(value).expanduser()
    if candidate.is_absolute() and candidate.is_file():
        return candidate.resolve().as_uri()
    if "://" not in value:
        host = value.split("/", 1)[0].split(":", 1)[0]
        protocol = "http" if host.casefold() in {"localhost", "127.0.0.1"} else "https"
        return f"{protocol}://{value}"
    return value


def is_address(value):
    value = value.strip()
    compact = not any(char.isspace() for char in value)
    return ("://" in value or value.lower().startswith("mailto:") or Path(value).is_absolute() or
            value.casefold() == "localhost" or (compact and any(mark in value for mark in (".", ":", "/", "\\"))))


def address_or_search(value, provider=DEFAULT_SEARCH):
    value = value.strip()
    if is_address(value):
        return page_address(value)
    parts = urlsplit(provider)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
        raise ValueError("Configure o buscador com um endereço HTTP ou HTTPS.")
    parameters = [(key, text) for key, text in parse_qsl(parts.query, keep_blank_values=True) if key != "q"]
    parameters.append(("q", value))
    return urlunsplit(parts._replace(query=urlencode(parameters)))


class ControlUpdate(Enum):
    EDITED = auto()
    RICH_TEXT = auto()
    MARKED = auto()
    UNMARKED = auto()


class ControlActions:
    def __init__(self, browser, ui, presentation, resources=None):
        self.browser = browser
        self.ui = ui
        self.presentation = presentation
        self.resources = resources

    def activate(self, item, submit=None, *, checked=None):
        if item.get("disabled") or item.get("readOnly"):
            self.ui.write("Controle indisponível para alteração.")
            return False
        kind = item["kind"]
        if kind == "edit":
            return self._edit(item, submit)
        if kind == "select":
            return self._select(item, submit)
        if kind == "frame":
            return self._perform(partial(self.browser.enter_frame, item), submit)
        if kind == "link" and self.resources and self.resources.handle(item.get("href", "")):
            return False
        if kind == "link":
            return self._perform(partial(self.browser.activate_link, item), submit)
        if checked is not None and editable_form_toggle(item):
            return self._perform(partial(self.browser.set_toggle, item, checked), submit)
        if kind in {"button", "toggle"}:
            action = self.browser.submit if submit_button(item) else self.browser.click
            return self._perform(partial(action, item), submit)
        self.ui.write("Este item é apenas para leitura.")
        return False

    def _perform(self, action, submit):
        if submit:
            submit(action)
            return "loading"
        self.confirm_update(action())
        return True

    def confirm_update(self, outcome):
        if outcome in (ControlUpdate.EDITED, ControlUpdate.RICH_TEXT):
            self.ui.trace("field_updated")
            if outcome is ControlUpdate.RICH_TEXT:
                self.presentation.notice("ok", "OK.", interruptible=True)
        elif outcome is ControlUpdate.MARKED:
            self.presentation.notice("option_on", "Marcado.")
        elif outcome is ControlUpdate.UNMARKED:
            self.presentation.notice("option_off", "Desmarcado.")

    def open_external(self, item):
        if item["kind"] in {"link", "frame"} and not item.get("disabled") and self.resources:
            self.resources.open_external(item.get("href", ""))
        else:
            self.ui.write("Selecione um elo ou quadro para abrir fora do Webvox.")

    def _edit(self, item, submit):
        secret = secret_input(item)
        removed = self._line_removed if multiline_input(item) else None
        initial = "" if secret else item["value"]
        rich = removed is not None and item["inputType"] == "contenteditable"
        options = {"insert_lines": True} if rich else {}
        value = self.ui.edit_field(initial, item.get("maxLength"), secret=secret, line_removed=removed, **options)
        if value is None or (not secret and value == initial):
            return False
        return self._perform(partial(self._apply_edit, item, value, rich), submit)

    def _apply_edit(self, item, value, rich):
        try:
            self.browser.edit(item, value)
        except BrowserError as error:
            if error.code != "stale element reference" or item["inputType"] != "contenteditable":
                raise
            # Alguns editores são recriados depois de carregar os scripts da página.
            page = self.browser.snapshot()
            matches = [other for other in page["items"] if other["kind"] == "edit"
                       and other.get("inputType") == item["inputType"]
                       and other.get("multiline") == item.get("multiline")
                       and other["key"] == item["key"] and other["value"] == item["value"]
                       and not other.get("readOnly") and not other.get("disabled")]
            if page["document"] != item["document"] or len(matches) != 1:
                raise
            self.browser.edit(matches[0], value)
        return ControlUpdate.RICH_TEXT if rich else ControlUpdate.EDITED

    def _line_removed(self):
        self.presentation.notice("line_removed", "Linha removida.")

    def _select(self, item, submit):
        choices = item["choices"]
        self.presentation.player.notice("select")
        if item["multiple"]:
            self.presentation.notice("multi_select", "Seleção múltipla. Use Enter para marcar ou desmarcar uma opção.")
        start = next((i for i, choice in enumerate(choices) if choice["selected"]), 0)
        index = self.ui.choose(
            item["text"], [choice["text"] + (" (marcado)" if choice["selected"] else "") for choice in choices],
            start, limit=lambda i: not choices[i]["disabled"],
        )
        if index is None:
            return False
        return self._perform(partial(self._apply_choice, choices[index], item["multiple"]), submit)

    def _apply_choice(self, choice, multiple):
        self.browser.select(choice)
        return ControlUpdate.UNMARKED if multiple and choice["selected"] else ControlUpdate.MARKED

