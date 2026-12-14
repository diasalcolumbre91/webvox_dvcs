"""Cenários de comandos, edição, recuperação, leitura e áudio."""

from contextlib import nullcontext
from concurrent.futures import Future
from dataclasses import replace
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import queue
import sqlite3
import smtplib
import struct
import subprocess
import sys
import tempfile
from threading import Event, get_ident
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch
from urllib.parse import parse_qs, urlsplit
from urllib.error import URLError
import winsound
import wave
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app
from apresentacao import Presentation
from carregamento import ChromeTransfer, PageTransfer, size_text
from edicao import FieldBuffer
from dados_login import CODE
from testar_catalogo_grande import LargeCatalogTests
from testar_margem import MarginTests
from arquivos_web import ChromeDownloads, WebFile, WebFileActions, WebViewDownloads, file_name, media_type
from audio_windows import (
    MAX_PCM_FORMATS, NavigationChannels, NavigationWave, WaveQueue, compact_pcm, navigation_formats,
    pcm_wave, play_commands, put_latest, run_wave_device,
)
from autenticacao_chrome import ChromeAuthentication
from buscador import BatchPages, scheduled_pages
from comandos import NavigationCommands
from controles import ControlActions, address_or_search, page_address
from correio import MailActions, MailSettings, SmtpTransport, mail_exclusions_file, mailbox
from driver import Browser, ELEMENT_KEY, chrome_binary, prepare_chrome_profile
from exportacao import PageExports, copy_to_clipboard, write_page
from favoritos import BookmarkMenu, BookmarkStore, DosvoxBookmarks, legacy_bookmarks
from ftp_fixture import DIRECTORY, FILE, ftp_server
from interface import DvcsUI, PAGE_DISPLAY_LIMIT, filter_keyboard_message
from liane import FRAGMENT_LENGTH, LianePageSpeech, LianeRenderer, serve, speech_fragments, voice_parameters
from janela import ReadingWindow, SoundCatalog
from leitura import ReadingCursor
from midia import MediaCommands
from preferencias import DEFAULT_HTTP_LANGUAGE, FILE_FIELDS, editor_command, proxy_capability, proxy_endpoint, request_language
from recursos import ResourceActions
from respostas_chrome import ChromeResponses, stop_chrome_loading
from sessao import ReadingSession
from smtp_fixture import smtp_server
from sons import SoundLibrary, SoundPlayer, wav_duration
from transferencias import FtpClient, FtpDownloads, FtpRequest, TransferCancelled, TransferFailed, TransferProgress, TransferWriteError
from transporte import BrowserError, WebDriverProcess, decode_download_log, driver_binary
from voz import AUDIO_FIELDS, AudioSettings, SpeechSettings, initialize_speech


def item(kind, identifier, text=None, **extra):
    return {"id": identifier, "key": identifier, "htmlId": identifier, "text": text or identifier,
            "kind": kind, "tags": [], "value": "", **extra}


def page(*items, document="doc", url="https://example.test/"):
    return {"items": items, "document": document, "url": url}


KEYS = SimpleNamespace(
    CIMA=b"\x00H", BAIXO=b"\x00P", ESQUERDA=b"\x00K", DIREITA=b"\x00M", TAB=b"\t", BACKSPACE=b"\x08",
    HOME=b"\x00G", END=b"\x00O", PAGEUP=b"\x00I", PAGEDOWN=b"\x00Q", ENTER=b"\r", ESC=b"\x1b",
    F1=b"\x00;", F2=b"\x00<", F3=b"\x00=", F4=b"\x00>", F5=b"\x00?", F6=b"\x00@", F12=b"\x00F",
    INSERT=b"\x00R", F7=b"\x00A", F8=b"\x00B", F9=b"\x00C", F11=b"\x00E", CONTROL_F1=b"\x00^", CONTROL_F4=b"\x00a", CONTROL_F5=b"\x00b",
    CONTROL_F8=b"\x00e", CONTROL_F9=b"\x00f", CONTROL_F11=b"\x00h",
    sintBip=Mock(), falaHora=Mock(), falaDia=Mock(), sintAmbiente=Mock(return_value=""),
)


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.browser = Mock()
        self.ui = Mock(dvcs=KEYS)
        self.ui.shift_pressed.return_value = False
        self.ui.caps_lock.return_value = False
        self.ui.waiting.return_value = False
        self.presentation = Mock()
        self.controls = Mock()
        self.catalog = Mock()
        self.bookmarks = Mock()
        self.exports = Mock()
        self.mail = Mock()
        self.bookmarks.preferred.return_value = ""
        self.session = ReadingSession(self.browser, Mock())
        self.commands = NavigationCommands(self.ui, self.session, self.controls, self.presentation,
                                           self.catalog, self.bookmarks, self.exports, mail=self.mail)
        self.items = [item("title", "Início"), item("heading", "Título"), item("text", "Frase"),
                      item("form", "Cadastro"), item("edit", "Nome"), item("button", "Enviar"),
                      item("link", "Elo"), item("end", "Fim")]
        self.browser.snapshot.return_value = page(*self.items)

    def test_quick_navigation_preserves_legacy_keys_and_moves_in_both_directions(self):
        self.session.apply({**page(*self.items), "quickPositions": {"heading": [1, 2], "heading2": [1, 2],
                                                                      "landmark": [1, 3]}})
        self.commands.reading = True
        for key, index in ((b"2", 1), (b"2", 2), (b"@", 1), (b"h", 2), (b"H", 1),
                           (b"d", 3), (b"D", 1), (b"b", 5), (b"B", 5)):
            self.commands.dispatch(key)
            self.assertEqual(index, self.session.cursor.index)
        self.commands.dispatch(b"!")
        self.ui.write.assert_called_with("Nenhum outro título de nível 1 nesta direção.")
        self.commands.dispatch(b"T")
        self.ui.write.assert_called_with("Início")
        self.commands.dispatch(b"\xa8")
        self.ui.write.assert_called_with("Nenhum outro título de nível 6 nesta direção.")

    def test_address_help_search_and_menu_external_commands(self):
        self.ui.edit.side_effect = ["?", "ação & música", "   "]
        self.assertEqual("continuous", self.commands.open())
        self.presentation.address_help.assert_called_once()
        target = self.browser.navigate.call_args.args[0]
        self.assertEqual("html.duckduckgo.com", urlsplit(target).hostname)
        self.assertEqual({"q": ["ação & música"], "kl": ["br-pt"]}, parse_qs(urlsplit(target).query))
        self.commands.dispatch(b"\n")
        self.controls.open_external.assert_called_once_with(self.items[0])
        self.commands.menu()
        self.commands.dispatch(b"h")
        self.exports.edit.assert_called_once_with(self.session.cursor.page)
        self.commands.dispatch(b"e")
        self.mail.share.assert_called_once_with(self.session.cursor.page)
        self.assertIsNone(self.commands.open())
        self.assertEqual("ação & música", self.ui.edit.call_args.args[1])
        self.presentation.notice.assert_called_with("cancel", "Abertura cancelada.", interruptible=True)

    def test_alt_letters_select_legacy_link_without_activating_it(self):
        self.session.apply({**page(*self.items), "accessKeys": {"f": 6}})
        self.commands.reading = True
        self.commands.dispatch(b"\x00\x21")
        self.assertEqual(self.items[6], self.session.cursor.current)
        self.presentation.access_confirmation.assert_called_once()
        self.presentation.announce.assert_called_once_with(self.items[6], rapid=False)
        self.controls.activate.assert_not_called()

        self.commands.dispatch(b"\x00\x10")
        self.ui.write.assert_called_once_with("Nenhum elo usa Alt mais Q nesta página.")
        self.assertEqual(self.items[6], self.session.cursor.current)
        self.ui.waiting.return_value = True
        self.commands.dispatch(b"\x00\x21")
        self.presentation.announce.assert_called_once()

    def test_control_c_uses_the_address_from_the_reader(self):
        self.commands.reading = True
        self.presentation.last_link = "https://example.test/atual#trecho"
        self.commands.dispatch(b"\x03")
        self.exports.copy_link.assert_called_once_with(self.presentation.last_link)

    def test_direct_ftp_and_an_ordinary_address_in_the_same_reader(self):
        self.commands.resources = Mock()
        self.commands.resources.handle.side_effect = [True, False]
        self.ui.edit.return_value = "ftp://localhost/teste.bin"
        self.assertIsNone(self.commands.open())
        self.commands.resources.handle.assert_called_once_with("ftp://localhost/teste.bin")
        self.browser.navigate.assert_not_called()
        self.assertFalse(self.commands.reading)
        self.commands.open("https://example.test/", read=False)
        self.browser.navigate.assert_called_once_with("https://example.test/")

    def test_query_uses_custom_provider_and_reports_invalid_addresses(self):
        self.ui.edit.return_value = "testes de leitura"
        self.commands.search_provider = "ftp://invalido/"
        self.assertIsNone(self.commands.open())
        self.browser.navigate.assert_not_called()
        self.ui.write.assert_called_with("Confira o endereço do buscador configurado.")
        self.commands.search_provider = "http://127.0.0.1:3110/busca?q=antigo&idioma=pt&vazio="
        self.assertEqual("continuous", self.commands.open())
        self.assertEqual("testes de leitura", self.commands.last_query)
        result = self.browser.navigate.call_args.args[0]
        self.assertEqual({"idioma": ["pt"], "vazio": [""], "q": ["testes de leitura"]},
                         parse_qs(urlsplit(result).query, keep_blank_values=True))

    def test_inspection_reports_markup_and_never_offers_a_password_value(self):
        password = item("edit", "Senha", htmlTag="INPUT", value="segredo", inputType="password")
        password["tags"] = ["INPUT", "FORM"]
        self.browser.snapshot.return_value = page(item("title", "Página"), password, item("text", "Trecho"))
        self.commands.open("https://example.test/")
        self.session.cursor.index = 1
        self.commands.dispatch(KEYS.HOME)
        self.ui.write.assert_called_with("INPUT, FORM")
        self.ui.inspect_text.assert_called_with("Senha")
        self.assertEqual(password, self.session.cursor.current)
        self.session.cursor.index = 2
        self.commands.dispatch(b"i")
        self.ui.write.assert_called_with("text")

    def test_reading_shortcuts_spell_review_and_return_at_the_document_position(self):
        address = "https://example.test/atual"
        link = item("link", "Leia mais", href="https://example.test/materia")
        snapshot = page(item("title", "Começo"), link, item("text", "Próximo item"), url=address)
        self.session.apply(snapshot)
        self.commands.reading = True
        self.session.cursor.index = 1
        self.ui.inspect_text.side_effect = [KEYS.CIMA, KEYS.BAIXO, KEYS.ESC, KEYS.ESC]
        self.commands.dispatch(KEYS.HOME)
        self.ui.inspect_text.assert_has_calls([call("Leia mais. https://example.test/materia"), call("Começo"),
                                               call("Leia mais. https://example.test/materia")])
        self.commands.dispatch(KEYS.F3)
        self.ui.inspect_text.assert_called_with(address)
        self.assertEqual(link, self.session.cursor.current)
        self.assertEqual("continuous", self.commands.dispatch(KEYS.F9))
        self.assertEqual(["Leia mais", "Próximo item"], list(self.ui.review_screen.call_args.args[0]))
        self.assertEqual(link, self.session.cursor.current)
        self.commands.dispatch(b"\x00\x84")
        self.assertEqual(0, self.session.cursor.index)
        self.browser.navigate.assert_not_called()

    def test_main_menu_echoes_t_once_before_the_prompt_only_for_direct_input(self):
        self.ui.edit.return_value = None
        self.commands.dispatch(b"T")
        self.ui.echo_option.assert_called_once_with(b"T")
        calls = [c[0] for c in self.ui.method_calls if c[0] in ("echo_option", "edit")]
        self.assertEqual(["echo_option", "edit"], calls)
        self.commands.dispatch(b"t", from_popup=True)
        self.commands.dispatch(KEYS.F1)
        self.commands.open("https://example.test/")
        self.commands.dispatch(b"t")
        self.ui.echo_option.assert_called_once_with(b"T")

    def test_original_menu_and_exit_prompts_are_not_spoken_twice(self):
        for played in (True, False):
            self.presentation.player.notice.return_value = played
            self.ui.confirm.return_value = False
            self.commands.dispatch(KEYS.ESC)
            self.presentation.player.notice.assert_called_with("confirm_exit", interruptible=True)
            self.ui.confirm.assert_called_with("Sair do Webvox? S ou Enter confirma. N ou Escape cancela.",
                                               speak=not played)
            self.commands.menu()
            self.ui.write.assert_called_with("Menu do Webvox." if played else "Qual a sua opção?", speak=not played)
            self.ui.write_page.assert_not_called()

    def test_keyboard_navigation_and_menus(self):
        send = self.commands.dispatch
        self.commands.menu()
        self.presentation.player.notice.assert_called_once_with("menu_choice", interruptible=True)
        self.ui.write.assert_called_once_with("Menu do Webvox.", speak=False)
        self.ui.write.reset_mock()
        self.ui.waiting.return_value = True
        self.commands.menu()
        self.ui.write.assert_not_called()
        self.ui.waiting.return_value = False
        self.ui.popup.return_value = None
        send(KEYS.BAIXO)
        self.ui.popup.assert_called_once()
        send(b"l")
        self.presentation.notice.assert_called_with("no_page", "Use T para abrir uma página.", interruptible=True)
        self.ui.edit.return_value = "example.test"
        send(b"T")
        self.browser.navigate.assert_called_with("https://example.test")
        self.assertEqual("Início", self.session.cursor.current["text"])
        send(KEYS.CIMA)
        self.presentation.notice.assert_called_with("first", "Início da leitura.", interruptible=True)
        send(b"h")
        self.assertEqual("Título", self.session.cursor.current["text"])
        send(b"\x00\x72")
        self.assertEqual("Frase", self.session.cursor.current["text"])

        send(b"\x00\x71")
        self.assertEqual("Título", self.session.cursor.current["text"])
        send(b"f")
        self.assertEqual("Cadastro", self.session.cursor.current["text"])
        send(b"e")
        self.assertEqual("Nome", self.session.cursor.current["text"])
        send(b"b")
        self.assertEqual("Enviar", self.session.cursor.current["text"])
        send(KEYS.TAB)
        self.assertEqual("Elo", self.session.cursor.current["text"])
        self.ui.shift_pressed.return_value = True
        send(KEYS.TAB)
        self.assertEqual("Enviar", self.session.cursor.current["text"])
        send(KEYS.BACKSPACE)
        self.assertEqual("Nome", self.session.cursor.current["text"])
        send(KEYS.ESQUERDA)
        self.assertEqual("Nome", self.session.cursor.current["text"])
        self.presentation.repeat_line.assert_called_with(self.items[4], rapid=False)
        send(KEYS.PAGEDOWN)
        self.assertEqual("Fim", self.session.cursor.current["text"])
        send(KEYS.PAGEUP)
        self.assertEqual("Início", self.session.cursor.current["text"])
        send(KEYS.END)
        send(KEYS.BAIXO)
        self.presentation.notice.assert_called_with("last", "Fim da leitura.", interruptible=True)
        send(b"\x00\x84")
        send(KEYS.F3)
        self.ui.write.assert_called_with("https://example.test/")
        self.ui.edit.return_value = "frase"
        send(KEYS.F5)
        self.assertEqual("Frase", self.session.cursor.current["text"])
        self.ui.edit.return_value = "inexistente"
        send(KEYS.F5)
        self.presentation.notice.assert_called_with("find_missing", "Texto não encontrado a partir desta posição.",
                                                    interruptible=True)
        send(KEYS.F6)
        self.ui.write.assert_called_with("29 por cento lido.")
        send(KEYS.ENTER)
        self.controls.activate.assert_called_with(self.items[2])
        send(b"r")
        self.browser.reload.assert_called_once()
        send(b"v")
        self.presentation.notice.assert_called_with("no_back", "Já está na primeira página.", interruptible=True)
        send(b"y")
        self.presentation.notice.assert_called_with("invalid", "Comando inválido. F1 abre a ajuda.",
                                                    interruptible=True)
        send(KEYS.ESC)
        self.assertFalse(self.commands.reading)
        self.ui.confirm.return_value = False
        self.assertIsNone(send(KEYS.ESC))
        self.ui.confirm.return_value = True
        self.assertEqual("quit", send(KEYS.ESC))
        self.assertEqual("quit", send(b"q"))

    def test_left_repeats_the_selected_line_without_moving_or_activating(self):
        before = item("link", "Elo anterior", node=1)
        line = item("text", "Linha atual", node=2)
        after = item("link", "Elo seguinte", node=3)
        self.browser.snapshot.return_value = page(item("title", "Página"), before, line, after)
        self.commands.open("https://example.test/")
        cursor = self.session.cursor
        for mode in ("normal", "resumido", "detalhado", "texto"):
            self.presentation.player.mode = mode
            for index, current in ((2, line), (3, after)):
                with self.subTest(mode=mode, kind=current["kind"]):
                    cursor.index = index
                    self.presentation.announce.reset_mock()
                    self.presentation.repeat_line.reset_mock()
                    self.commands.dispatch(KEYS.ESQUERDA)
                    self.presentation.repeat_line.assert_called_once_with(current, rapid=mode in {"normal", "resumido"})
                    self.presentation.announce.assert_not_called()
                    self.assertEqual(index, cursor.index)
        self.controls.activate.assert_not_called()
        self.commands.dispatch(KEYS.BACKSPACE)
        self.assertEqual(before, cursor.current)
        self.presentation.player.mode = "normal"
        self.commands.dispatch(KEYS.BACKSPACE)
        self.assertEqual(before, cursor.current)
        self.presentation.notice.assert_called_with("no_control", "Nenhum outro elo ou controle nesta direção.",
                                                    interruptible=True)

    def test_cached_cursor_keeps_working_while_chrome_is_busy(self):
        self.session.open("https://example.test/")
        self.commands.reading = True
        self.browser.snapshot.reset_mock()
        self.session.worker = Mock()
        slow = Future()
        slow.set_running_or_notify_cancel()
        self.session.worker.submit.return_value = slow
        self.assertFalse(self.session.observe())
        self.commands.dispatch(KEYS.BAIXO)
        self.commands.dispatch(KEYS.BAIXO)
        self.assertEqual("Frase", self.session.cursor.current["text"])
        self.browser.snapshot.assert_not_called()
        slow.set_exception(BrowserError("lento", "transport timeout"))
        self.assertTrue(self.session.observation_ready())
        self.assertFalse(self.session.observe())
        self.assertIsNone(self.session.observation)
        self.assertEqual("loading", self.commands.open("https://example.test/nova"))
        with self.assertRaises(BrowserError):
            self.commands.finish_navigation()
        self.commands.dispatch(KEYS.BAIXO)
        self.assertEqual("Cadastro", self.session.cursor.current["text"])

    def test_unassigned_key_keeps_recovery_and_latest_selection(self):
        self.session.apply(page(*self.items))
        self.commands.reading = True
        self.session.worker = Mock()
        observation = Future()
        observation.set_running_or_notify_cancel()
        self.session.worker.submit.return_value = observation
        self.assertFalse(self.session.observe())
        for key in (KEYS.F11, b"\x00\x85"):
            self.commands.dispatch(key)
            self.assertIsNone(self.session.navigation)
            self.assertIs(self.session.observation, observation)
        self.session.worker.submit.assert_called_once()
        self.commands.dispatch(KEYS.BAIXO)
        observation.set_result(dict(page(*self.items, document="novo"), recovered="transport closed"))
        self.assertTrue(self.session.observation_ready())
        self.assertTrue(self.session.observe())
        self.assertTrue(self.session.restored)
        self.assertEqual("Título", self.session.cursor.current["text"])
        self.assertFalse(self.session.history)

    def test_restart_after_a_dialog_does_not_add_a_spurious_history_entry(self):
        current = dict(page(*self.items), tab="webview2", top_address="https://example.test/")
        self.session.apply(current)
        self.session.cursor.move(1)
        restored = dict(current, document="após diálogo", tab="webview2-2")
        self.session.apply(restored, observe_navigation=True)
        self.assertTrue(self.session.restored)
        self.assertEqual("Título", self.session.cursor.current["text"])
        self.assertFalse(self.session.history)
        self.session.apply(dict(restored, document="outra", top_address="https://example.test/outra",
                                tab="webview2-3"), observe_navigation=True)
        self.assertFalse(self.session.restored)
        self.assertEqual(1, len(self.session.history))

    def test_delayed_observation_retries_early_until_the_browser_replies(self):
        self.session.apply(page(*self.items))
        self.session.worker = Mock()
        timeout, normal = Future(), Future()
        timeout.set_exception(BrowserError("demora", "transport timeout"))
        normal.set_result(None)
        self.session.worker.submit.side_effect = [timeout, normal]
        window = ReadingWindow(self.ui, self.commands, self.presentation, self.session)
        with patch("janela.time.monotonic", side_effect=(1, 1.1)):
            window.refresh()
            self.assertTrue(self.session.observation_delayed)
            self.assertAlmostEqual(1.08, window.next_refresh)
            window.refresh()
            self.assertFalse(self.session.observation_delayed)
            self.assertAlmostEqual(1.75, window.next_refresh)

    def test_recovery_waits_for_late_content_and_respects_paused_reader(self):
        title = item("title", "Índice")
        one, two = item("link", "Primeiro"), item("link", "Segundo")
        old = page(title, one, two)
        empty = page(title, item("end", "Fim"), document="novo")
        ready = page(title, item("text", "Inserido"), one, two, document="novo")
        self.session.apply(old)
        self.session.cursor.index = 1
        self.commands.reading = True
        window = ReadingWindow(self.ui, self.commands, self.presentation, self.session)
        self.browser.snapshot.side_effect = [dict(empty, recovered="timeout"), ready]
        window.refresh()
        self.assertIsNotNone(self.session.recovery)
        self.assertIs(self.session.cursor.page, old)
        self.commands.dispatch(KEYS.DIREITA)
        window.refresh()
        self.assertEqual(two, self.session.cursor.current)
        self.assertEqual(3, self.session.cursor.index)
        self.assertIsNone(self.session.recovery)
        self.assertFalse(window.continuous)
        self.ui.write.assert_called_with("Navegador recuperado.")
        self.assertEqual([], self.session.history)
        empty = dict(empty, document="segundo reinício")
        with patch("sessao.monotonic", side_effect=[0, 0.1, 3]):
            self.assertFalse(self.session.apply(dict(empty, recovered="timeout")))
            self.assertTrue(self.session.apply(empty))
        self.assertEqual(title, self.session.cursor.current)
        self.assertFalse(self.session.restored)
        self.session.trace.assert_any_call("browser_recovered", reason="timeout", restored=False)

    def test_worker_confirms_edit_and_selection_only_after_browser_acceptance(self):
        field = item("edit", "Nome", inputType="text")
        choice = {"text": "Porto", "disabled": False, "selected": False}
        selector = item("select", "Cidade", multiple=False, choices=[choice])
        current = page(field, selector)
        self.session.apply(current)
        self.commands.reading = True
        self.commands.controls = ControlActions(self.browser, self.ui, self.presentation)
        self.session.worker = Mock()
        self.ui.edit_field.return_value = "Ana"
        self.ui.choose.return_value = 0
        self.browser.snapshot.return_value = current
        self.ui.pending_key = KEYS.BAIXO
        for index in (0, 1):
            self.session.cursor.index = index
            self.session.worker.submit.return_value = pending = Future()
            self.assertEqual("loading", self.commands.activate())
            self.assertTrue(self.session.saving_field())
            fetch, save = self.session.worker.submit.call_args.args
            pending.set_result(fetch(save))
            if not index:
                self.browser.edit.assert_called_once_with(field, "Ana")
                self.ui.trace.assert_not_called()
            else:
                self.browser.select.assert_called_once_with(choice)
                self.presentation.notice.assert_not_called()
            self.commands.finish_navigation()
            self.assertFalse(self.session.saving_field())
            if not index:
                self.ui.trace.assert_called_once_with("field_updated")
                self.assertEqual(KEYS.BAIXO, self.ui.pending_key)
            else:
                self.presentation.notice.assert_called_once_with("option_on", "Marcado.")
        self.session.cursor.index = 0
        self.session.worker.submit.return_value = pending = Future()
        self.commands.activate()
        pending.set_exception(BrowserError("Campo inválido"))
        with self.assertRaisesRegex(BrowserError, "Campo inválido"):
            self.commands.finish_navigation()
        self.ui.discard_field_keys.assert_called_once()

    def test_pending_text_is_discarded_when_password_field_changes(self):
        name = item("edit", "nome", inputType="text")
        secret = item("edit", "senha", inputType="password")
        self.commands.reading = True
        self.session.apply(page(name, secret))
        self.session.worker = Mock()
        self.ui.pending_key = KEYS.TAB
        self.ui.field_keys_waiting.return_value = True
        self.assertEqual(("senha", "password"), self.commands.field_after_move())
        self.ui.pending_key = KEYS.F1
        self.assertIsNone(self.commands.field_after_move())
        self.ui.pending_key = KEYS.BAIXO
        self.session.worker.submit.return_value = request = Future()
        self.session.start_navigation(Mock(), "edit")
        request.set_result((page(name, dict(secret, inputType="text")), None))
        self.commands.finish_navigation()
        self.ui.discard_field_keys.assert_called_once()
        self.ui.write.assert_called_once_with("O próximo campo mudou. Confira a página antes de digitar novamente.")

    def test_inline_edits_and_s_to_submit(self):
        field = item("edit", "Nome", inputType="text")
        note = item("edit", "Mensagem", inputType="textarea")
        search = item("edit", "Pesquisar", inputType="textarea", inlineSearch=True)
        send = item("button", "Enviar", inputType="submit")
        reset = item("button", "Limpar", inputType="reset")
        single = item("edit", "Assunto", inputType="contenteditable", multiline=False)
        self.browser.snapshot.return_value = page(item("title", "Começo"), field, note, search, single, send, reset)
        self.controls.activate.return_value = False
        self.commands.open("https://example.test/")
        self.assertFalse(self.commands.move(1, continuous=True))
        self.controls.activate.assert_called_once_with(field)
        self.controls.activate.reset_mock()
        self.assertFalse(self.commands.move(1, continuous=True))
        self.controls.activate.assert_not_called()
        self.commands.dispatch(KEYS.ENTER)
        self.controls.activate.assert_called_once_with(note)
        self.assertFalse(self.commands.move(1, continuous=True))
        self.controls.activate.assert_called_with(search)
        self.assertFalse(self.commands.move(1, continuous=True))
        self.controls.activate.assert_called_with(single)
        self.assertFalse(self.commands.move(1, continuous=True))
        self.presentation.announce.assert_called_with(send, rapid=False)
        self.controls.activate.return_value = True
        self.commands.dispatch(b"s")
        self.controls.activate.assert_called_with(send)
        self.presentation.notice.assert_called_with("form_submitting", "Submetendo formulário.", interruptible=True)
        self.assertFalse(self.commands.move(1, continuous=True))
        self.presentation.announce.assert_called_with(reset, rapid=False)
        self.browser.reset_form.return_value = None
        self.commands.dispatch(b"s")
        self.browser.reset_form.assert_called_once_with(reset)

    def test_google_search_uses_enter_and_s_for_both_button_variants(self):
        for label, input_type in (("Pesquisa Google", "button"), ("Google Search", "submit")):
            with self.subTest(label=label, input_type=input_type):
                control = item("button", label, inputType=input_type)
                self.session.apply(page(item("title", "Google"), control, url="https://www.google.com/"))
                self.commands.reading = True
                self.controls.activate.reset_mock()
                self.controls.activate.return_value = False
                self.session.cursor.index = 0
                self.commands.move(1, continuous=True)
                self.presentation.announce.assert_called_with(control, rapid=False)
                self.commands.dispatch(KEYS.ENTER)
                self.commands.dispatch(b"s")
                self.assertEqual([call(control), call(control)], self.controls.activate.call_args_list)

        ordinary = item("button", "Pesquisa Google", inputType="button")
        self.session.apply(page(item("title", "Outro site"), ordinary, url="https://example.test/"))
        self.session.cursor.index = 1
        self.controls.activate.reset_mock()
        self.commands.dispatch(b"s")
        self.controls.activate.assert_not_called()
        self.presentation.announce.assert_called_with(ordinary, rapid=False)

    def test_aria_login_stops_reading_and_activates_only_the_requested_button(self):
        reveal = item("button", "Mostrar senha", inputType="button", loginButton=False)
        login = item("button", "Entrar", inputType="button", htmlTag="DIV", loginButton=True)
        self.browser.snapshot.return_value = page(item("title", "Acesso"), reveal, login)
        self.session.apply(self.browser.snapshot.return_value)
        self.commands.controls = ControlActions(self.browser, self.ui, self.presentation)
        self.commands.reading = True
        self.assertTrue(self.commands.move(1, continuous=True))
        self.commands.dispatch(b"s")
        self.browser.submit.assert_not_called()
        self.browser.click.assert_not_called()
        self.assertFalse(self.commands.move(1, continuous=True))
        for key in (b"s", KEYS.ENTER):
            self.commands.dispatch(key)
            self.browser.submit.assert_called_once_with(login)
            self.browser.submit.reset_mock()
        self.browser.click.assert_not_called()
        login["disabled"] = True
        self.commands.dispatch(b"s")
        self.browser.submit.assert_not_called()

    def test_form_feedback_is_spoken_once_until_the_reader_moves_or_the_document_changes(self):
        login = item("button", "Entrar", inputType="button", loginButton=True)
        original = dict(page(login), formAlerts=["Aviso anterior"])
        changed = dict(original, formAlerts=["Aviso anterior", "Confira o e-mail."])
        self.session.apply(original)
        self.commands.reading = True
        self.commands.controls = ControlActions(self.browser, self.ui, self.presentation)
        self.session.worker = worker = Mock()
        window = ReadingWindow(self.ui, self.commands, self.presentation, self.session)

        def submit(result=original, outcome=False):
            self.session.apply(original)
            worker.submit.return_value = future = Future()
            self.assertEqual("loading", self.commands.dispatch(b"s"))
            future.set_result((result, outcome))
            self.commands.finish_navigation()

        submit(changed)
        self.ui.write_page.assert_called_once_with("Aviso da página. Confira o e-mail.")
        self.assertFalse(self.commands.announce_form_response())
        self.ui.write_page.reset_mock()
        submit()
        self.ui.write_page.assert_called_once_with("Botão acionado. Aguarde a resposta da página.")
        self.session.observation = Future()
        self.session.observation.set_result(changed)
        window.refresh()
        self.ui.write_page.assert_called_with("Aviso da página. Confira o e-mail.")
        self.assertIs(login, self.session.cursor.current)
        self.assertFalse(self.commands.announce_form_response())
        code = item("edit", "Código", inputType="tel", oneTimeCode=True)
        submit(dict(page(login, code), positions={"edit": [1]}))
        self.ui.write_page.assert_called_with("Aviso da página. Novo campo de código de verificação.")
        submit(outcome="Campo obrigatório.")
        self.assertIsNone(self.commands.form_response)
        self.ui.write.assert_called_with("O navegador pediu uma correção. Campo obrigatório.")
        submit()
        self.commands.dispatch(KEYS.ESQUERDA)
        self.assertIsNone(self.commands.form_response)
        submit()
        with patch("comandos.monotonic", return_value=float("inf")):
            self.assertFalse(self.commands.announce_form_response())
        self.assertIsNone(self.commands.form_response)
        submit()
        self.session.apply(dict(changed, document="outro"))
        self.assertFalse(self.commands.announce_form_response())
        self.assertIsNone(self.commands.form_response)

    def test_checkbox_and_radio_keys_apply_to_editable_native_inputs(self):
        checkbox = item("toggle", "Avisos", htmlTag="INPUT", inputType="checkbox", checked=False)
        radio = item("toggle", "Tarde", htmlTag="INPUT", inputType="radio", checked=False)
        custom = item("toggle", "Controle ARIA", htmlTag="DIV", inputType="checkbox", checked=False)
        self.browser.snapshot.return_value = page(item("title", "Formulário"), checkbox, radio, custom)
        self.session.apply(self.browser.snapshot.return_value)
        self.commands.reading = True
        self.commands.controls = ControlActions(self.browser, self.ui, self.presentation)
        self.assertFalse(self.commands.move(1, continuous=True))
        self.assertFalse(self.commands.move(1, continuous=True))
        self.assertTrue(self.commands.move(1, continuous=True))
        self.session.cursor.index = 1
        self.commands.dispatch(b"S")
        self.commands.dispatch(b"n")
        self.commands.dispatch(KEYS.ENTER)
        self.browser.set_toggle.assert_has_calls([call(checkbox, True), call(checkbox, False)])
        self.browser.click.assert_called_once_with(checkbox)
        self.session.cursor.index = 2
        self.commands.dispatch(b"n")
        self.commands.dispatch(b"s")
        self.browser.set_toggle.assert_called_with(radio, True)
        self.assertEqual(3, self.browser.set_toggle.call_count)
        self.session.cursor.index = 3
        self.commands.dispatch(b"s")
        self.commands.dispatch(b"n")
        self.presentation.announce.assert_called_with(custom, rapid=False)
        self.presentation.notice.assert_called_with("invalid", "Comando inválido. F1 abre a ajuda.", interruptible=True)
        self.assertEqual(3, self.browser.set_toggle.call_count)
        self.session.cursor.index = 1
        self.session.navigation = SimpleNamespace(mode="activate", transfer=None)
        self.commands.dispatch(b"s")
        self.ui.write.assert_called_with("A página ainda está carregando.")
        self.assertEqual(3, self.browser.set_toggle.call_count)

    def test_confirmed_reset_restores_the_form_cursor_only_if_the_reset_succeeds(self):
        form = item("form", "Cadastro", node=11)
        button = item("button", "Limpar", inputType="reset")
        snapshot = page(item("title", "Começo"), form, button)
        self.browser.snapshot.return_value = snapshot
        self.commands.open("https://example.test/")
        self.presentation.notice.reset_mock()
        self.session.cursor.index = 2
        self.session.worker = Mock()
        for key, outcome, selected in ((b"s", None, button), (KEYS.ENTER, 11, form)):
            request = Future()
            self.session.worker.submit.return_value = request
            self.assertEqual("loading", self.commands.dispatch(key))
            request.set_result((snapshot, outcome))
            self.commands.finish_navigation()
            self.assertEqual(selected, self.session.cursor.current)
        self.presentation.notice.assert_called_once_with("form_reset", "Formulário recriado.", interruptible=True)

    def test_switch_voice_announces_only_the_voice_the_dvcs_selected(self):
        self.commands.open("https://example.test/")
        self.presentation.notice.reset_mock()
        self.ui.change_voice.side_effect = ["alternative", "original", None]
        for _ in range(3):
            self.commands.dispatch(KEYS.CONTROL_F4)
        self.assertEqual([
            call("voice_alternative", "Lendo com a síntese alternativa.", interruptible=True),
            call("voice_original", "Lendo com a síntese original.", interruptible=True),
        ], self.presentation.notice.call_args_list)

    def test_t_receives_all_keys_during_transfer_and_resets_clicks_on_next_load(self):
        self.ui.edit.return_value = "https://example.test/teste%20de%20carga?x=1"
        self.presentation.player.settings.loading_click = False
        self.session.worker = Mock()
        self.session.worker.submit.side_effect = [Future(), Future(), Future()]
        self.assertEqual("loading", self.commands.dispatch(b"t"))
        pending = self.session.navigation
        self.commands.dispatch(KEYS.BACKSPACE)
        self.ui.write_page.assert_called_with("0 por cento.")
        pending.transfer.counts = (512, 2048)
        for key in (KEYS.BACKSPACE, KEYS.ENTER, KEYS.F1, b"t", b"l", b"q", KEYS.DIREITA):
            self.commands.dispatch(key)
            self.ui.write_page.assert_called_with("25 por cento de 2048 bytes. teste de carga")
        self.commands.dispatch(b" ")
        self.assertTrue(pending.transfer.clicks)
        self.presentation.player.loading_beep.assert_called_once()
        self.ui.confirm.return_value = True
        self.assertEqual("loading", self.commands.dispatch(KEYS.ESC))
        pending.future.set_result(self.session.restore_interrupted_link(None))
        self.commands.finish_navigation()
        self.assertIsNone(self.session.cursor.current)
        self.assertEqual("loading", self.commands.dispatch(b"t"))
        self.assertFalse(self.session.navigation.transfer.clicks)

    def test_download_keeps_silence_and_consumes_keys_until_the_browser_finishes(self):
        self.commands.files = Mock()
        inbox = self.commands.files.inbox = ChromeDownloads(ROOT)
        url = self.ui.edit.return_value = "https://example.test/anexo"
        self.presentation.player.settings.loading_click = True
        self.session.worker = Mock()
        future = self.session.worker.submit.return_value = Future()
        self.commands.dispatch(b"t")
        self.commands.dispatch(b" ")
        guid = str(uuid4())
        inbox.collect([("Page.downloadWillBegin", url, guid, "gravacao.wav"),
                       ("Page.downloadProgress", guid, "inProgress", 256, 1024)])
        future.set_result(({**page(item("title", "Origem")), "download_started": True}, None))
        self.commands.finish_navigation()
        self.assertTrue(self.session.loading_page())
        self.assertFalse(self.session.transfer().clicks)
        self.commands.dispatch(KEYS.BACKSPACE)
        self.ui.write_page.assert_called_with("25 por cento de 1024 bytes. gravacao.wav")
        self.commands.dispatch(b" ")
        self.assertTrue(self.session.transfer().clicks)
        self.ui.confirm.return_value = True
        self.commands.dispatch(KEYS.ESC)
        self.browser.cancel_download.assert_called_once_with(guid)
        inbox.collect([("Page.downloadProgress", guid, "canceled")])
        self.assertFalse(self.session.loading_input())
        self.assertFalse(self.session.loading_page())

    def test_http_link_accepts_space_and_reports_received_bytes(self):
        self.session.apply(page(item("link", "Elo", href="https://example.test/pagina")))
        self.commands.reading = True
        self.session.worker = Mock()
        self.controls.activate.side_effect = lambda item, submit: submit(self.browser.activate_link) or "loading"
        self.commands.dispatch(KEYS.ENTER)
        transfer = self.session.transfer()
        self.session.worker.submit.call_args.args[1]()
        self.browser.activate_link.assert_called_once_with(transfer=transfer)
        transfer.counts = (50, 100)
        self.commands.dispatch(b" ")
        self.assertFalse(transfer.clicks)
        self.commands.dispatch(KEYS.DIREITA)
        self.ui.write_page.assert_called_with("50 por cento de 100 bytes. pagina")

    def test_clicks_follow_received_blocks_and_pause_during_silence(self):
        transfer = PageTransfer("https://example.test/", True)
        self.assertTrue(transfer.click_due(0))
        self.assertFalse(transfer.click_due(.1))
        transfer.counts = (1024, None)
        self.assertTrue(transfer.click_due(.12))
        transfer.counts = (2048, None)
        self.assertFalse(transfer.click_due(.13))
        self.assertTrue(transfer.click_due(.18))
        self.assertTrue(transfer.click_due(.54))
        transfer.clicks = False
        transfer.counts = (3072, None)
        self.assertFalse(transfer.click_due(1))

    def test_chromium_transfer_ignores_subframes_and_counts_encoded_bytes(self):
        transfer = PageTransfer("https://example.test/", True)
        monitor = ChromeTransfer("tab", transfer)
        receive = monitor.receive
        params = dict(type="Document", frameId="tab", requestId="main",
                      response={"headers": {"Content-Length": "131072", "Content-Encoding": "gzip"}})
        receive("Network.responseReceived", params)
        receive("Network.responseReceived", dict(params, frameId="other", requestId="child"))
        receive("Network.dataReceived", {"requestId": "child", "dataLength": 500})
        receive("Network.dataReceived", {"requestId": "main", "dataLength": 60000, "encodedDataLength": 32768})
        self.assertEqual("25 por cento de 128 K. example.test", transfer.report())
        receive("Network.loadingFinished", {"requestId": "main"})
        self.assertEqual((131072, 131072), transfer.counts)
        receive("Network.responseReceived", dict(params, response={"headers": {}}))
        receive("Network.dataReceived", {"requestId": "main", "dataLength": 357})
        self.assertEqual("357 bytes", transfer.report())
        self.assertEqual("64 K", size_text(65536 + 512))
        self.assertEqual("65 K", size_text(65536 + 513))

    def test_enter_link_locks_navigation_until_result_and_announces_back(self):
        source = page(item("title", "Começo"), item("link", "Elo"), item("text", "Linha antiga"))
        self.browser.snapshot.return_value = source
        self.session.open("https://example.test/")
        selected = self.session.cursor.move(1)
        self.commands.reading = True
        self.session.worker = worker = Mock()
        request = Future()
        worker.submit.return_value = request

        def activate(item, navigate):
            self.assertEqual(selected, item)
            navigate(self.browser.activate_link)
            return "loading"

        self.controls.activate.side_effect = activate
        self.assertEqual("loading", self.commands.dispatch(KEYS.ENTER))
        self.assertTrue(self.session.loading_link())
        for key in (KEYS.BAIXO, b"s", KEYS.ENTER):
            self.commands.dispatch(key)
            self.ui.write.assert_called_with("0")
        self.ui.confirm.return_value = False
        self.commands.dispatch(KEYS.ESC)
        self.ui.confirm.assert_called_with("Cancelar o carregamento? S confirma e N continua.", speak=False)
        self.browser.stop_loading.assert_not_called()
        self.controls.activate.assert_called_once()
        self.assertEqual(selected, self.session.cursor.current)
        request.set_result((page(item("title", "Destino"), document="novo"), None))
        self.assertEqual("continuous", self.commands.finish_navigation())
        self.assertFalse(self.session.loading_link())
        worker.submit.return_value = request = Future()
        self.assertEqual("loading", self.commands.dispatch(b"v"))
        self.presentation.notice.assert_called_with("back", "Voltando à página anterior.", interruptible=True)
        request.set_result((source, None))
        self.assertEqual("continuous", self.commands.finish_navigation())
        self.assertEqual(selected, self.session.cursor.current)

    def test_cancel_loading_keeps_origin_and_history_with_pending_or_running_request(self):
        link = item("link", "Elo")
        source = {**page(item("title", "Origem"), link), "tab": "aba"}
        target = {**page(item("title", "Destino"), document="novo", url="https://example.test/destino"), "tab": "aba"}
        self.browser.handle.return_value = "aba"
        self.ui.confirm.return_value = True
        for running in (False, True):
            with self.subTest(running=running):
                self.session.apply(source)
                self.session.cursor.index = 1
                self.commands.reading = True
                self.presentation.notice.reset_mock()
                self.browser.stop_loading.reset_mock()
                self.session.worker = worker = Mock()
                pending, recovery = Future(), Future()
                worker.submit.side_effect = [pending, recovery]
                self.session.start_navigation(self.browser.activate_link, "link")
                origin = self.session.save()
                if running:
                    self.assertTrue(pending.set_running_or_notify_cancel())
                    self.browser.snapshot.side_effect = [target, source]
                else:
                    self.browser.snapshot.side_effect = [source]
                self.assertEqual("loading", self.commands.dispatch(KEYS.ESC))
                self.assertEqual(running, self.browser.stop_loading.called)
                self.assertEqual(not running, pending.cancelled())
                self.assertTrue(self.session.loading_link())
                self.assertFalse(self.session.loading_page())
                recover, saved_origin, stop = worker.submit.call_args.args
                self.assertEqual(origin, saved_origin)
                recovery.set_result(recover(saved_origin, stop))
                self.assertIsNone(self.commands.finish_navigation())
                self.assertEqual(link, self.session.cursor.current)
                self.assertEqual([], self.session.history)
                self.presentation.notice.assert_called_with("ftp_interrupted", "Recepção interrompida.")
        self.browser.back.assert_called_once()

    def test_interruption_can_disconnect_a_stuck_host_before_restoring_origin(self):
        address = "https://example.test/"
        self.session.apply(dict(page(item("link", "Notícia")), tab="anterior", top_address=address))
        self.session.worker = worker = Mock()
        self.session.interrupts = interrupts = Mock()
        previous = self.session.save()
        pending, recovery, stop = Future(), Future(), Future()
        worker.submit.side_effect = [pending, recovery, Future()]
        interrupts.submit.return_value = stop
        self.session.start_navigation(Mock(), "link")
        pending.set_running_or_notify_cancel()
        self.assertTrue(self.session.interrupt_load())
        interrupts.submit.assert_called_once_with(self.browser.stop_loading)
        self.browser.navigate.assert_not_called()
        stop.set_result(True)
        self.browser.snapshot.return_value = dict(self.session.cursor.page, tab="novo", entry="outra")
        recover, origin, stopped = worker.submit.call_args.args
        recovery.set_result(recover(origin, stopped))
        self.session.finish_navigation()
        self.browser.navigate.assert_called_once_with(address)
        self.assertEqual("Notícia", self.session.cursor.current["text"])
        self.browser.snapshot.return_value = dict(self.session.cursor.page, top_address="https://outra.test/")
        with self.assertRaisesRegex(BrowserError, "elo de origem"):
            self.session.restore_interrupted_link(previous, stop)
        self.session.download = Mock(finished=False, guid="guia")
        self.assertTrue(self.session.interrupt_load())
        worker.submit.assert_called_with(self.browser.cancel_download, "guia")
        self.session.navigation.future.set_result(None)
        self.assertIsNone(self.commands.finish_navigation())
    def test_alert_suspends_navigation_without_replaying_the_command(self):
        link = item("link", "Elo escolhido")
        source = page(item("title", "Origem"), link)
        target = page(item("title", "Destino"), document="novo")
        self.session.apply(source)
        self.session.cursor.move(1)
        self.commands.reading = True
        self.session.worker = worker = Mock()
        interrupted, continued = Future(), Future()
        worker.submit.side_effect = [interrupted, continued]
        action = self.browser.activate_link
        self.session.start_navigation(action, "link")
        interrupted.set_exception(BrowserError("Aviso", "unexpected alert open"))
        self.browser.alert.return_value = "Confirma a abertura?"
        self.ui.confirm.return_value = True
        window = ReadingWindow(self.ui, self.commands, self.presentation, self.session)

        self.assertEqual("loading", window.attempt(self.commands.finish_navigation))
        self.browser.answer_alert.assert_called_once_with(True)
        self.assertEqual([call(self.session.fetch_after, action), call(self.session.fetch_after)],
                         worker.submit.call_args_list)
        self.assertTrue(self.session.loading_link())
        self.presentation.notice.assert_not_called()
        continued.set_result((target, None))
        self.assertEqual("continuous", self.commands.finish_navigation())
        self.assertEqual(target, self.session.cursor.page)
        self.assertEqual(link, self.session.history[-1].position[0])

    def test_cancelled_backward_navigation_keeps_the_current_position_and_history(self):
        source = page(item("title", "Origem"), item("link", "Elo escolhido"))
        current = item("text", "Posição atual")
        target = page(item("title", "Destino"), item("text", "Outro trecho"), current, document="novo")
        self.session.apply(source)
        self.session.cursor.move(1)
        previous = self.session.save()
        self.session.history.append(previous)
        self.session.apply(target)
        self.session.cursor.index = 2
        self.session.worker = worker = Mock()
        interrupted, continued = Future(), Future()
        worker.submit.side_effect = [interrupted, continued]
        self.commands.reading = True
        self.assertEqual("loading", self.commands.dispatch(b"v"))
        interrupted.set_exception(BrowserError("Aviso", "unexpected alert open"))
        self.browser.alert.return_value = "Sair da página?"
        self.ui.confirm.return_value = False
        window = ReadingWindow(self.ui, self.commands, self.presentation, self.session)

        self.assertEqual("loading", window.attempt(self.commands.finish_navigation))
        self.browser.answer_alert.assert_called_once_with(False)
        continued.set_result((target, None))
        self.assertEqual("continuous", self.commands.finish_navigation())
        self.assertEqual(current, self.session.cursor.current)
        self.assertEqual([previous], self.session.history)

    def test_action_that_removes_a_frame_drops_its_history_and_restores_the_parent(self):
        outer = item("frame", "Quadro removido")
        footer = item("text", "Fim do documento principal")
        title = item("title", "Documento principal")
        source = page(title, outer, footer)
        self.session.apply(source)
        self.session.cursor.move(1)
        self.session.history.append(self.session.save())
        current = {**page(item("title", "Documento do quadro"), document="quadro"), "frames": ("externo",)}
        self.session.apply(current)
        self.session.worker = worker = Mock()
        request = Future()
        worker.submit.return_value = request
        self.session.start_navigation(self.browser.click, "activate")

        request.set_result((page(title, footer), None))
        self.assertEqual(("activate", True, None), self.session.finish_navigation())
        self.assertEqual(footer, self.session.cursor.current)
        self.assertEqual([], self.session.history)

    def test_http_errors_announce_server_status(self):
        for status, message in ((403, "O servidor de example.test recusou o acesso. Erro HTTP 403."),
                                (404, "O servidor de example.test respondeu com erro HTTP 404.")):
            self.presentation.notice.reset_mock()
            self.browser.snapshot.return_value = {**page(item("title", "Falha")), "status": status}
            self.assertIsNone(self.commands.open("https://example.test/"))
            self.assertFalse(self.commands.reading)
            self.ui.write.assert_any_call(message)
            self.presentation.notice.assert_has_calls([
                call("http_error", "Página não foi trazida.", interruptible=True),
                call("http_reply", "Mensagem do servidor.", interruptible=True),
            ])
        self.presentation.notice.reset_mock()
        self.browser.snapshot.return_value = {**page(item("title", "Verificação"), url="https://www.google.com/sorry/index"),
                                              "status": 429}
        self.assertIsNone(self.commands.open("https://www.google.com/search?q=Dosvox"))
        self.assertTrue(self.commands.reading)
        self.presentation.notice.assert_called_once_with("contacting", "Contactando...", interruptible=False)
        self.ui.write.assert_any_call("O Google recebeu a pesquisa e pediu uma verificação. "
                                      "Pressione Ctrl+Page Up e Enter para abrir o quadro reCAPTCHA no Webvox.")

    def test_invalid_or_unsupported_address_leaves_current_page_intact(self):
        current = self.browser.snapshot.return_value
        self.session.apply(current)
        self.session.worker = Mock()
        self.assertIsNone(self.commands.open("gopher://example.test/"))
        self.presentation.notice.assert_called_once_with(
            "unsupported_protocol", "Este programa só aceita páginas HTTP ou FTP.")
        self.ui.write.assert_called_with("Use HTTP, HTTPS, FTP ou um arquivo local.", speak=False)
        self.assertIsNone(self.commands.open("https://[inválido/"))
        self.ui.write.assert_called_with("O endereço informado é inválido.")
        self.session.worker.submit.assert_not_called()
        self.assertEqual(current, self.session.cursor.page)

    def test_silent_http_navigation_displays_contact_status_without_speech(self):
        self.assertIsNone(self.commands.open("http://localhost:8080/", read=False))
        self.browser.navigate.assert_called_once_with("http://localhost:8080/")
        self.presentation.notice.assert_not_called()
        self.ui.write.assert_called_once_with("Contactando...", speak=False)
        self.assertFalse(self.commands.reading)

    def test_google_verification_enters_frame_after_it_appears(self):
        address = "https://www.google.com/sorry/index"
        title = item("title", "Verificação")
        verification = {**page(title, url=address), "status": 429}
        self.session.apply(verification)
        self.assertTrue(self.commands.report_http_error())
        self.commands.dispatch(KEYS.ENTER)
        self.ui.write.assert_called_with("Aguarde o quadro de verificação carregar.")
        self.controls.activate.assert_not_called()
        frame = item("frame", "reCAPTCHA", href="https://www.google.com/recaptcha/api2/anchor")
        self.session.apply({**page(title, frame, url=address), "status": 429})
        self.browser.snapshot.return_value = page(item("title", "reCAPTCHA"), document="quadro")
        self.controls.activate.return_value = True
        self.assertEqual("continuous", self.commands.open_verification_when_ready())
        self.controls.activate.assert_called_once_with(frame)
        self.assertIsNone(self.commands.verification_request)
        self.commands.verification_request = "outra pagina"
        self.assertIsNone(self.commands.open_verification_when_ready())
        self.assertIsNone(self.commands.verification_request)

    def test_google_verification_pauses_at_checkbox_without_activating_it(self):
        verification = page(item("title", "Verificação"),
                            item("frame", "reCAPTCHA", href="https://www.google.com/recaptcha/api2/anchor"),
                            url="https://www.google.com/sorry/index")
        self.session.apply(verification)
        self.commands.report_http_error()
        self.session.worker = worker = Mock()
        request = Future()
        worker.submit.return_value = request

        def enter_frame(item, navigate):
            navigate(self.browser.enter_frame)
            return "loading"

        self.controls.activate.side_effect = enter_frame
        self.assertEqual("loading", self.commands.dispatch(KEYS.ENTER))
        checkbox = item("toggle", "Não sou um robô")
        request.set_result((page(item("title", "reCAPTCHA"), checkbox, document="quadro"), None))
        self.assertIsNone(self.commands.finish_navigation())
        self.assertEqual(checkbox, self.session.cursor.current)
        self.presentation.announce.assert_called_with(checkbox)
        self.controls.activate.assert_called_once()
        self.ui.write.assert_called_with("Pressione Enter para ativar a caixa de verificação. "
                                         "Se for necessário um desafio adicional, use V, Ctrl+Page Up e Enter.")

    def test_google_verification_only_offers_the_reader(self):
        verification = page(item("title", "Verificação"), url="https://www.google.com/sorry/index")
        self.session.apply(verification)
        self.assertTrue(self.commands.report_http_error())
        self.ui.write.assert_called_with("O Google recebeu a pesquisa e pediu uma verificação. "
                                         "Pressione Ctrl+Page Up e Enter para abrir o quadro reCAPTCHA no Webvox.")
        self.commands.dispatch(KEYS.ENTER)
        self.ui.write.assert_called_with("Aguarde o quadro de verificação carregar.")
        self.assertEqual(self.commands.verification_request, verification["document"])
        self.controls.activate.assert_not_called()

    def test_google_verification_prefers_visible_challenge_and_points_to_audio(self):
        verification = page(
            item("title", "Verificação"),
            item("frame", "reCAPTCHA", href="https://www.google.com/recaptcha/api2/anchor"),
            item("frame", "Desafio", href="https://www.recaptcha.net/recaptcha/enterprise/bframe?hl=pt-BR"),
            item("frame", "Outro quadro", href="https://example.test/recaptcha/api2/bframe"),
            url="https://www.google.com.br/sorry/index")
        self.session.apply(verification)
        self.commands.report_http_error()
        self.controls.activate.return_value = True
        self.ui.write.reset_mock()
        audio = item("button", "Verificação por áudio", htmlId="recaptcha-audio-button")
        challenge = page(item("title", "Desafio"), item("button", "Ajuda", disabled=True),
                         item("button", "Outra opção"), audio, document="desafio",
                         url="https://www.recaptcha.net/recaptcha/enterprise/bframe?hl=pt-BR")
        self.browser.snapshot.return_value = challenge
        self.assertIsNone(self.commands.dispatch(KEYS.ENTER))
        self.controls.activate.assert_called_once_with(verification["items"][2])
        self.assertEqual(audio, self.session.cursor.current)
        self.presentation.announce.assert_called_with(audio)
        self.ui.write.assert_not_called()

    def test_f11_is_silent_and_does_not_interrupt_the_reader(self):
        self.session.apply(page(*self.items))
        self.commands.reading = True
        window = ReadingWindow(self.ui, self.commands, self.presentation, self.session)
        window.continuous = True

        def keys():
            yield KEYS.F11
            yield b"\x00\x85"
            self.assertTrue(window.continuous)
            self.assertEqual("Início", self.session.cursor.current["text"])
            self.assertIsNone(self.session.navigation)
            self.presentation.interrupt_audio.assert_not_called()
            self.ui.stop_speech.assert_not_called()
            self.ui.write.assert_not_called()
            yield b"q"

        self.ui.key.side_effect = keys()
        window.run(None)
        self.presentation.interrupt_audio.assert_called_once()
        self.ui.stop_speech.assert_called_once()

    def test_google_verification_resumes_reading_after_the_results_arrive(self):
        verification = {**page(item("title", "Verificação"), url="https://www.google.com/sorry/index"), "status": 429}
        self.session.apply(verification)
        self.commands.report_http_error()
        self.assertTrue(self.commands.reading)
        self.session.worker = worker = Mock()
        worker.submit.return_value = request = Future()
        self.session.wake = Mock()
        self.assertFalse(self.session.observe())
        request.set_result(page(item("title", "Resultados"), document="resultado"))
        self.session.wake.assert_called_once_with(request)
        window = ReadingWindow(self.ui, self.commands, self.presentation, self.session)
        window.refresh()
        self.assertTrue(window.continuous)
        self.assertEqual("Resultados", self.session.cursor.current["text"])

    def test_download_result_preserves_cursor_and_offers_inline_files(self):
        self.session.open("https://example.test/")
        self.session.cursor.move(1)
        self.commands.files = Mock()
        self.session.worker = worker = Mock()
        request = Future()
        worker.submit.return_value = request
        self.commands.open("https://example.test/arquivo")
        request.set_result(({**self.session.cursor.page, "download_started": True}, None))
        self.assertIsNone(self.commands.finish_navigation())
        self.assertEqual("Título", self.session.cursor.current["text"])
        self.commands.files.offer_page.assert_not_called()
        inline = {**page(item("title", "Áudio"), document="novo"), "mime": "audio/wav"}
        worker.submit.return_value = request = Future()
        self.commands.open("https://example.test/audio")
        request.set_result((inline, None))
        self.commands.files.offer_page.return_value = True
        self.assertIsNone(self.commands.finish_navigation())
        self.commands.files.offer_page.assert_called_once_with(inline, self.session)

    def test_navigation_completion_preserves_history_and_reload_position(self):
        self.session.open("https://example.test/")
        self.commands.reading = True
        self.session.cursor.move(1)
        self.session.worker = worker = Mock()

        def immediate(action, *args, **options):
            result = Future()
            result.set_result(action(*args, **options))
            return result

        worker.submit.side_effect = immediate
        self.browser.snapshot.return_value = page(item("title", "Destino"), document="nova", url="https://example.test/nova")
        self.assertEqual("loading", self.commands.open("https://example.test/nova"))
        self.assertTrue(self.session.navigation_ready())
        self.commands.dispatch(KEYS.ENTER)
        self.ui.write.assert_any_call("A página ainda está carregando.")
        self.assertEqual("continuous", self.commands.finish_navigation())
        self.assertEqual("Destino", self.session.cursor.current["text"])
        self.browser.snapshot.return_value = page(*self.items)
        self.assertEqual("loading", self.commands.back())
        self.assertEqual("continuous", self.commands.finish_navigation())
        self.assertEqual("Título", self.session.cursor.current["text"])
        self.assertFalse(self.session.history)
        self.browser.snapshot.return_value = page(*self.items, document="recarregado")
        self.assertEqual("loading", self.commands.reload())
        self.assertEqual("continuous", self.commands.finish_navigation())
        self.assertEqual("Título", self.session.cursor.current["text"])
        self.assertFalse(self.session.history)

    def test_address_history_can_supply_a_url(self):
        self.ui.edit.side_effect = lambda *args, **options: options["down"]()
        self.bookmarks.browse.side_effect = ["https://example.test/salva", None]
        self.assertEqual("continuous", self.commands.open(read=False))
        self.browser.navigate.assert_called_with("https://example.test/salva")
        self.assertIsNone(self.commands.open())
        self.bookmarks.open.assert_not_called()
        self.assertFalse(
            any(c.args[0] == "cancel" for c in self.presentation.notice.call_args_list))
        self.bookmarks.resume_pending = True
        self.assertTrue(self.commands.returning_to_catalog())

    def test_global_commands_and_failed_open(self):
        send = self.commands.dispatch
        self.ui.edit.return_value = None
        send(b"t")
        self.presentation.notice.assert_called_with("cancel", "Abertura cancelada.", interruptible=True)
        self.browser.navigate.side_effect = BrowserError("URL inválida")
        with self.assertRaisesRegex(BrowserError, "URL inválida"):
            self.commands.open("http://localhost")
        self.presentation.notice.assert_called_with("load_error", "Não foi possível abrir a página.")
        self.presentation.player.next_profile.return_value = "detalhado"
        send(b"m")
        self.ui.write.assert_called_with("Perfil sonoro detalhado.")
        self.presentation.bell_links = True
        send(KEYS.F2)
        self.assertFalse(self.presentation.bell_links)
        send(KEYS.F12)
        self.catalog.assert_called_once()
        send(KEYS.F1)
        self.presentation.menu_help.assert_called_once()

    def test_legacy_title_repeat_search_and_menu_address(self):
        send = self.commands.dispatch
        self.ui.edit.return_value = "https://example.test/"
        send(b"n")
        self.assertFalse(self.commands.reading)
        send(KEYS.F3)
        self.ui.edit.assert_called_with("Editar o endereço da página.", "https://example.test/")
        self.assertTrue(self.commands.reading)
        send(KEYS.CONTROL_F5)
        self.ui.write.assert_called_with("Use F5 para informar o texto a buscar.")
        self.ui.edit.return_value = "frase"
        self.browser.snapshot.return_value = page(*self.items, item("text", "Outra frase"))
        self.session.refresh()
        send(KEYS.F5)
        self.assertEqual("Frase", self.session.cursor.current["text"])
        send(KEYS.CONTROL_F5)
        self.assertEqual("Outra frase", self.session.cursor.current["text"])
        send(b"t")
        self.ui.write.assert_called_with("Início")
        self.assertEqual("Outra frase", self.session.cursor.current["text"])
        self.presentation.player.toggle_text_profile.return_value = "texto"
        send(KEYS.CONTROL_F9)
        self.ui.write.assert_called_with("Perfil sonoro texto.")

    def test_continuous_stop_and_missing_kind(self):
        self.assertEqual("continuous", self.commands.open("http://localhost"))
        self.assertEqual("continuous", self.commands.dispatch(b" "))
        self.commands.edge(True)
        self.assertFalse(self.commands.move(1, continuous=True))
        self.commands.dispatch(b"f")
        self.ui.write.assert_called_with("Nenhum outro formulário nesta direção.")

    def test_page_navigation_starts_reading_but_edits_leave_the_cursor_paused(self):
        self.commands.open("http://localhost")
        self.commands.move(1, {"link"})
        self.browser.snapshot.return_value = page(item("title", "Destino"), document="destino")
        self.assertEqual("continuous", self.commands.activate())
        self.assertEqual("Destino", self.session.cursor.current["text"])
        self.assertEqual("continuous", self.commands.reload())
        self.browser.snapshot.return_value = page(*self.items)
        self.assertEqual("continuous", self.commands.back())
        self.assertEqual("Elo", self.session.cursor.current["text"])
        self.browser.snapshot.return_value = page(*self.items[:6], item("link", "Elo", title="Atualizado"), self.items[-1])
        self.assertIsNone(self.commands.activate())
        self.assertEqual("Elo", self.session.cursor.current["text"])

    def test_legacy_local_file_and_menu_shortcuts(self):
        send = self.commands.dispatch
        send(b"z")
        self.presentation.notice.assert_called_with("menu_invalid", "Opção inválida. F1 abre a ajuda.",
                                                    interruptible=True)
        send(b"r")
        self.presentation.notice.assert_called_with("no_reload_page", "Não tenho página na memória.")
        self.ui.write.assert_called_with("Use T para abrir uma página.")
        self.ui.edit.side_effect = [None, "arquivo-ausente.html", str(ROOT / "testes/paginas/inicio.html")]
        send(b"a")
        self.browser.navigate.assert_not_called()
        send(b"a")
        self.presentation.notice.assert_called_with("missing_file", "Este arquivo não existe.")
        send(b"a")
        self.assertFalse(self.commands.reading)
        self.browser.navigate.assert_called_once_with((ROOT / "testes/paginas/inicio.html").as_uri())
        send(b"r")
        self.browser.reload.assert_called_once()
        send(KEYS.F8)
        send(KEYS.CONTROL_F8)
        KEYS.falaHora.assert_called_once()
        KEYS.falaDia.assert_called_once()
        self.commands.last_query = "consulta anterior"
        self.bookmarks.set_preferred.return_value = False
        send(b"p")
        self.assertEqual("consulta anterior", self.commands.last_query)
        self.bookmarks.set_preferred.return_value = True
        send(b"p")
        self.bookmarks.set_preferred.assert_called_with(self.session.cursor.page)
        self.assertEqual("", self.commands.last_query)
        send(b"s")
        self.bookmarks.open.assert_called_with(self.session.cursor.page, self.commands.open, manage=False)
        send(b"\x13")
        self.bookmarks.open.assert_called_with(self.session.cursor.page, self.commands.open, manage=True)
        send(b"g")
        send(b"o")
        self.exports.save.assert_has_calls([call(self.session.cursor.page), call(self.session.cursor.page, original=True)])
        send(b"x")
        self.exports.copy.assert_called_once_with(self.session.cursor.page)

    def test_position_fallback_and_observed_navigation(self):
        cursor = ReadingCursor()
        cursor.replace(page(*self.items))
        cursor.move(1, {"button"})
        cursor.replace(page(*self.items[:4], self.items[-1]))
        self.assertEqual("Fim", cursor.current["text"])
        cursor.replace(page(*self.items, url="https://example.test/#Elo"))
        self.assertEqual("Elo", cursor.current["text"])
        cursor.replace(page(*self.items, url="https://example.test/#nao-existe"))
        self.assertEqual("Elo", cursor.current["text"])
        cursor.replace(page(*self.items, item("text", "Destino", anchors=["seção"]),
                            document="nova", url="https://example.test/#se%C3%A7%C3%A3o"))
        self.assertEqual("Destino", cursor.current["text"])
        self.session.open("http://localhost")
        self.browser.snapshot.return_value = page(item("title", "Nova"), url="https://example.test/nova")
        self.session.refresh(observe_navigation=True)
        self.assertEqual(1, len(self.session.history))
        self.browser.snapshot.return_value = page(*self.items)
        self.assertTrue(self.session.back())
        self.browser.back.assert_called_once()
        self.assertEqual("Início", self.session.cursor.current["text"])


class ControlAndAudioTests(unittest.TestCase):
    def setUp(self):
        self.browser = Mock()
        self.ui = Mock()
        self.ui.waiting.return_value = False
        self.presentation = Mock()
        self.actions = ControlActions(self.browser, self.ui, self.presentation)

    def test_edit_sound_and_double_click_follow_field_and_profile(self):
        player = SoundPlayer(SoundLibrary(ROOT), Mock(), self.ui.waiting, queue=Mock())
        view = Presentation(self.ui, player, Mock())
        typing = "tag:normal:INPUT"
        empty = "empty_field"
        for mode, control, expected in (
            ("normal", item("edit", "Nome", tags=["INPUT"], inputType="text"), [typing, empty]),
            ("normal", item("edit", "Busca", inputType="textarea", inlineSearch=True), [typing, empty]),
            ("normal", item("edit", "Nome", inputType="text", value=" "), [typing]),
            ("normal", item("edit", "Senha", inputType="password"), [typing]),
            ("normal", item("edit", "Notas", inputType="textarea"), [typing, typing]),
            ("normal", item("edit", "ID", inputType="text", readOnly=True, tags=["INPUT"]), []),
            ("normal", item("toggle", "A", inputType="radio", checked=True, tags=["INPUT"]), ["radio"]),
            ("detalhado", item("edit", "Nome", inputType="text"), [empty]),
            ("resumido", item("edit", "Nome", inputType="text"), []),
            ("texto", item("edit", "Nome", inputType="text"), []),
        ):
            with self.subTest(mode=mode, control=control):
                player.mode = mode
                player.queue.reset_mock()
                view.announce(control)
                self.assertEqual(expected, [c.kwargs["event"] for c in player.queue.submit.call_args_list])
                if empty in expected:
                    self.assertIs(player.queue.submit.call_args.args[0], player.copy_samples)

    def test_field_cues_and_enter_instruction_are_specific_to_each_profile(self):
        player = SoundPlayer(SoundLibrary(ROOT), Mock(), self.ui.waiting, queue=Mock())
        view = Presentation(self.ui, player, Mock())
        typing = "tag:normal:INPUT"
        for mode, kind, flags, count, text in (
            ("normal", "text", {}, 1, "Nome. Ana."),
            ("normal", "contenteditable", {}, 2, "Nome. Ana."),
            ("normal", "contenteditable", {"multiline": False}, 1, "Nome. Ana."),
            ("normal", "textarea", {"inlineSearch": True}, 1, "Nome. Ana."),
            ("normal", "textarea", {"disabled": True}, 0, "Nome. Ana. Indisponível."),
            ("normal", "textarea", {"readOnly": True}, 0, "Nome. Ana. Somente leitura."),
            ("detalhado", "text", {}, 0, "Nome. Campo de edição. Ana."),
            ("detalhado", "textarea", {}, 0, "Nome. Campo de edição. Tecle Enter para editar. Ana."),
            ("detalhado", "contenteditable", {}, 0, "Nome. Campo de edição. Tecle Enter para editar. Ana."),
        ):
            with self.subTest(mode=mode, kind=kind, flags=flags):
                player.mode = mode
                player.queue.reset_mock()
                self.ui.write_page.reset_mock()
                view.announce(item("edit", "Nome", tags=["INPUT"], value="Ana", inputType=kind, **flags))
                self.assertEqual([typing] * count, [c.kwargs["event"] for c in player.queue.submit.call_args_list])
                self.ui.write_page.assert_called_once_with(text)
        player.mode = "normal"
        self.ui.write_page.reset_mock()
        view.announce(item("edit", "Campo de edição", inputType="contenteditable"))
        self.ui.write_page.assert_not_called()
        player.mode = "detalhado"
        view.announce(item("edit", "Campo de edição", inputType="contenteditable"))
        self.ui.write_page.assert_called_once_with("Campo de edição. Tecle Enter para editar.")
        for mode in ("texto", "resumido"):
            player.mode = mode
            self.ui.write_page.reset_mock()
            view.announce(item("edit", "Campo de edição", inputType="contenteditable"))
            self.ui.write_page.assert_called_once_with("Campo de edição")

    def test_disabled_selection_and_confirmation(self):
        self.assertFalse(self.actions.activate(item("button", "Salvar", disabled=True)))
        self.assertFalse(self.actions.activate(item("text", "Frase")))
        choices = [{"text": "A", "selected": True, "disabled": True},
                   {"text": "B", "selected": False, "disabled": False}]
        menu = item("select", "Menu", choices=choices, multiple=True)
        self.ui.choose.return_value = None
        self.assertFalse(self.actions.activate(menu))
        self.ui.choose.return_value = 1
        self.assertTrue(self.actions.activate(menu))
        self.browser.select.assert_called_once_with(choices[1])
        self.presentation.notice.assert_called_with("option_on", "Marcado.")
        self.assertFalse(self.ui.choose.call_args.kwargs["limit"](0))
        self.ui.choose.return_value = 0
        self.assertTrue(self.actions.activate(item("select", "Menu", choices=[{**choices[0], "disabled": False}], multiple=True)))
        self.presentation.notice.assert_called_with("option_off", "Desmarcado.")
        reset = item("button", "Limpar", inputType="reset")
        self.assertTrue(self.actions.activate(reset))
        self.browser.click.assert_called_with(reset)
        submit = item("button", "Enviar", inputType="submit")
        self.assertTrue(self.actions.activate(submit))
        self.browser.submit.assert_called_once_with(submit)

    def test_editor_cancellation_and_redaction(self):
        field = item("edit", "Nome", inputType="text")
        self.ui.edit_field.return_value = None
        self.assertFalse(self.actions.activate(field))
        password = item("edit", "Senha", inputType="password")
        self.ui.edit_field.return_value = None
        self.assertFalse(self.actions.activate(password))
        self.ui.edit_field.return_value = ""
        self.assertTrue(self.actions.activate(password))
        self.browser.edit.assert_called_once_with(password, "")
        self.browser.reset_mock()
        self.ui.edit_field.return_value = "segredo"
        self.assertTrue(self.actions.activate(password))
        self.ui.edit_field.assert_called_with("", None, secret=True, line_removed=None)
        self.browser.edit.assert_called_once_with(password, "segredo")
        self.ui.write.assert_not_called()
        code = item("edit", "Código", inputType="tel", oneTimeCode=True, maxLength=6, value="anterior")
        self.ui.edit_field.return_value = CODE
        self.assertTrue(self.actions.activate(code))
        self.ui.edit_field.assert_called_with("", 6, secret=True, line_removed=None)
        self.browser.edit.assert_called_with(code, CODE)

    def test_recreated_multiline_editor_must_match_document_label_and_value(self):
        original = item("edit", "Texto", inputType="contenteditable", value="um", document="doc")
        replacement = {**original, "node": 10}
        self.ui.edit_field.return_value = "um\ndois"
        stale = BrowserError("mudou", "stale element reference")
        self.browser.edit.side_effect = [stale, None]
        self.browser.snapshot.return_value = page(replacement)
        self.assertTrue(self.actions.activate(original))
        self.browser.edit.assert_called_with(replacement, "um\ndois")
        self.assertTrue(self.ui.edit_field.call_args.kwargs["insert_lines"])
        self.browser.edit.side_effect = stale
        for changed in (page(replacement, document="novo"), page(replacement, original),
                        page({**replacement, "inputType": "text"}), page({**replacement, "multiline": False}),
                        page({**replacement, "value": "três"}), page({**replacement, "readOnly": True})):
            self.browser.snapshot.return_value = changed
            with self.assertRaises(BrowserError):
                self.actions.activate(original)

    def test_textarea_and_google_inline_search(self):
        field = item("edit", "Mensagem", inputType="textarea", value="Primeira")
        self.ui.edit_field.side_effect = ["Primeira", "Outra", "Dosvox UFRJ"]
        self.assertFalse(self.actions.activate(field))
        self.browser.edit.assert_not_called()
        self.assertTrue(self.actions.activate(field))
        self.browser.edit.assert_called_once_with(field, "Outra")
        self.ui.edit_field.call_args.kwargs["line_removed"]()
        self.presentation.notice.assert_called_with("line_removed", "Linha removida.")
        search = item("edit", "Pesquisar", inputType="textarea", inlineSearch=True, maxLength=2048)
        self.assertTrue(self.actions.activate(search))
        self.ui.edit_field.assert_called_with("", 2048, secret=False, line_removed=None)

    def test_sound_failures_and_visual_announcements(self):
        library = SoundLibrary(ROOT)
        trace = Mock()
        player = SoundPlayer(library, trace)
        with patch("sons.winsound.PlaySound", side_effect=RuntimeError("sem áudio")):
            self.assertFalse(player.notice("exit"))
            self.assertFalse(player.notice("inexistente"))
        self.assertEqual("audio_error", trace.call_args.args[0])
        self.assertEqual("detalhado", player.next_profile())
        self.assertEqual("texto", player.toggle_text_profile())
        self.assertEqual("detalhado", player.toggle_text_profile())
        self.assertEqual("resumido", player.next_profile())
        self.assertEqual("texto", player.next_profile())
        self.assertEqual("normal", player.next_profile())
        view = Presentation(self.ui, Mock(mode="texto"), trace)
        view.player.tags.return_value = set()
        view.announce(item("image", "Foto"))
        self.ui.write_page.assert_called_with("Imagem. Foto")
        view.announce(item("toggle", "Aviso", inputType="radio", checked=True))
        self.ui.write_page.assert_called_with("Aviso. Marcado.")
        view.announce(item("toggle", "Aviso", inputType="checkbox", checked=False))
        self.ui.write_page.assert_called_with("Aviso. Desmarcado.")
        view.announce(item("end", "Final"))
        view.announce(item("form_end", "Fim do formulário"))
        view.announce(item("edit", "Nome", inputType="text", value="Ana", readOnly=True))
        self.ui.write_page.assert_called_with("Nome. Ana. Somente leitura.")
        view.announce(item("select", "Categorias", choices=[{"text": "A", "selected": True}], disabled=True))
        self.ui.write_page.assert_called_with("Categorias. Lista de seleção. Seleção: A Indisponível.")
        view.help()
        view.player.notice.assert_has_calls([call(f"WVAJUN{i}", interruptible=False) for i in range(1, 6)])
        view.player.notice.assert_any_call("help_leave_reading", interruptible=False)
        view.menu_help()
        view.player.notice.assert_any_call("WBAJU06", interruptible=False)

    def test_repeat_line_uses_only_speech_and_cancels_the_previous_cue(self):
        link = item("link", "Acesso à notícia", href="https://example.test/noticia")
        link["tags"] = ["A HREF"]
        for mode in ("normal", "resumido", "detalhado", "texto"):
            with self.subTest(mode=mode):
                player = Mock(mode=mode)
                view = Presentation(self.ui, player, Mock())
                self.ui.reset_mock()
                rapid = mode in {"normal", "resumido"}
                view.repeat_line(link, rapid=rapid)
                self.assertEqual([call.cancel_async()], player.mock_calls)
                if rapid:
                    self.ui.stop_for_navigation.assert_called_once_with()
                    self.ui.defer_navigation_text.assert_called_once_with("Acesso à notícia")
                    self.ui.write_page.assert_not_called()
                else:
                    self.ui.write_page.assert_called_once_with("Acesso à notícia")
                self.assertEqual(link["href"], view.last_link)

        self.ui.waiting.return_value = True
        self.ui.reset_mock()
        view.repeat_line(item("button", "Continuar"), rapid=True)
        self.ui.defer_navigation_text.assert_not_called()
        self.ui.waiting.return_value = False
        view.repeat_line(item("button", "Continuar"))
        self.ui.write_page.assert_called_once_with("Botão Continuar.")

    def test_links_use_semantic_cues_and_read_only_the_label(self):
        library = SoundLibrary(ROOT)
        output = Mock()
        player = SoundPlayer(library, Mock(), self.ui.waiting, queue=output)
        view = Presentation(self.ui, player, Mock())
        link = item("link", "Acesso à notícia")
        link["tags"] = ["A HREF"]
        self.ui.dvcs.sintBip.reset_mock()
        view.announce(link)
        self.ui.write_page.assert_called_once_with("Acesso à notícia")
        self.ui.dvcs.sintBip.assert_not_called()
        output.submit.assert_called_once()
        samples = output.submit.call_args.args[0]
        with wave.open(BytesIO(samples.raw), "rb") as heard, wave.open(str(library.lookup["somtags/tchi.wav"]), "rb") as source:
            expected_period = (b"\x00\x00" * 4 + b"\x00\xf0" * 4 + b"\x00\xe0" * 4 + b"\x00\xd0" * 4 +
                               b"\x00\xc0" * 4 + b"\x00\xd0" * 4 + b"\x00\xe0" * 4 + b"\x00\xf0" * 4)
            self.assertEqual(expected_period, heard.readframes(32))
            heard.setpos(2048)
            self.assertEqual(source.readframes(source.getnframes()), heard.readframes(heard.getnframes()))
        view.announce(link, rapid=True)
        self.assertEqual(2, output.submit.call_count)
        self.assertAlmostEqual(512 / 11025 + 0.25, output.submit.call_args.kwargs["duration_cue"])
        self.ui.write_page.assert_called_with("Acesso à notícia")
        area = {**link, "tags": ["AREA HREF"], "text": "Elo do mapa"}
        view.announce(area)
        self.assertEqual("link_beep", output.submit.call_args.kwargs["event"])
        self.ui.write_page.assert_called_with("Elo do mapa")
        view.bell_links = False
        view.announce(link)
        self.assertEqual(player.samples[library.lookup["somtags/tchi.wav"]][0], output.submit.call_args.args[0])
        self.ui.write_page.assert_called_with("Acesso à notícia")
        view.bell_links = True
        with patch.object(player, "play", return_value=True) as play:
            player.mode = "detalhado"
            view.announce(link)
            self.ui.write_page.assert_called_with("Acesso à notícia")
            play.assert_called_once_with(library.lookup["somtags/tchi.wav"], "tag:detalhado:A HREF", interruptible=True)
            player.mode = "resumido"
            self.ui.dvcs.sintBip.reset_mock()
            view.announce(link)
            self.ui.write_page.assert_called_with("Acesso à notícia")
            self.ui.dvcs.sintBip.assert_not_called()
            player.mode = "texto"
            view.announce(link)
            self.ui.dvcs.sintBip.assert_called_once()

    def test_reader_remembers_last_address_after_moving_to_text(self):
        player = Mock(mode="resumido")
        player.tags.return_value = set()
        view = Presentation(self.ui, player, Mock())
        self.assertEqual("", view.last_link)
        address = "https://example.test/not%C3%ADcia#trecho"
        view.announce(item("link", "Notícia", href=address))
        view.announce(item("text", "Próximo parágrafo"))
        view.announce(item("link", "Ação sem endereço", href=""))
        self.assertEqual(address, view.last_link)
        area = "https://example.test/mapa"
        view.announce(item("link", "Área do mapa", tags=["AREA HREF"], href=area))
        self.assertEqual(area, view.last_link)

    def test_link_bips_with_multiple_or_non_pcm_tag_recordings(self):
        library = SoundLibrary(ROOT)
        output = Mock()
        player = SoundPlayer(library, Mock(), self.ui.waiting, queue=output)
        details = {"link_beep": True}
        with patch.object(player, "_play_samples", return_value=False) as signal, patch.object(player, "play") as play:
            self.assertEqual({"A HREF", "B"}, player.tags(["A HREF", "B"], link_beep=True))
            signal.assert_called_once_with(player.beep_samples, 512 / 11025, "link_beep", **details)
            self.assertEqual(2, play.call_count)
            play.reset_mock()
            library.profiles["normal"]["A HREF"] = [library.lookup["somtags/detalhe/pucc.wav"]]
            self.assertEqual({"A HREF"}, player.tags(["A HREF"], link_beep=True))
            play.assert_called_once()
            with patch.object(player, "_samples", side_effect=OSError("WAV ausente")):
                self.assertEqual(set(), player.tags(["A HREF"], link_beep=True))
            signal.return_value = True
            self.assertEqual(set(), player.tags(["A HREF", "B"], link_beep=True))

    def test_prepares_link_and_separator_waves_before_the_first_arrow(self):
        library = SoundLibrary(ROOT)
        output = Mock()
        player = SoundPlayer(library, Mock(), self.ui.waiting, queue=output)
        link = library.lookup["somtags/tchi.wav"]
        separator = library.lookup["somtags/msgsent.wav"]
        library.profiles["normal"]["AUSENTE"] = [ROOT / "som" / "inexistente.wav"]
        player.prepare_navigation_sounds()
        output.prepare.assert_called_once()
        recordings = output.prepare.call_args.args
        self.assertIs(player.link_cues[link], recordings[0])
        self.assertIn(player.beep_samples, recordings)
        self.assertIn(player.samples[separator][0], recordings)
        output.submit.assert_not_called()
        with patch.object(Path, "read_bytes", side_effect=OSError("sem acesso ao disco")):
            self.assertEqual({"A HREF"}, player.tags(["A HREF"], link_beep=True))
            self.assertEqual({"HR"}, player.tags(["HR"]))
        self.assertIn(link, player.link_cues)
        self.assertIn(separator, player.samples)

    def test_interrupted_pcm_is_not_reused_until_windows_releases_the_buffer(self):
        returned, release = Event(), Event()
        def reset():
            returned.set()
            self.assertTrue(release.wait(2))

        with patch("audio_windows.NavigationWave", side_effect=[Mock(), Mock()]):
            channels = NavigationChannels()
        try:
            first = channels.current
            first.header.flags = 0
            first.release.side_effect = reset
            channels.release()
            self.assertTrue(returned.wait(2))
            self.assertIsNot(first, channels.current)
            self.assertFalse(channels.pending.done())
            release.set()
            channels.prepare(b"formato")
            self.assertIsNone(channels.pending)
            first.prepare.assert_called_once_with(b"formato")
        finally:
            release.set()
            channels.close()
        device = NavigationWave()
        device.api = Mock()
        device.api.waveOutOpen.return_value = 0
        reserved = device.prepare(b"elos")
        for index in range(MAX_PCM_FORMATS):
            device.prepare(bytes([index]))
        self.assertIs(device.prepare(b"elos"), reserved)
        self.assertEqual(MAX_PCM_FORMATS, len(device.devices))
        device.close()
        self.assertEqual(MAX_PCM_FORMATS + 1, device.api.waveOutClose.call_count)

    def test_navigation_formats_deduplicate_and_limit_custom_profiles(self):
        sounds = [pcm_wave(bytes(32), 1, rate) for rate in (11025, 22050, 44100)]
        formats = navigation_formats([b"erro", *sounds, *sounds])
        self.assertEqual(3, len(formats))
        self.assertEqual(formats, navigation_formats(sounds))
        recordings = [pcm_wave(bytes(32), 1, rate) for rate in range(16000, 16030)]
        self.assertEqual(MAX_PCM_FORMATS - 1, len(navigation_formats(recordings)))

    def test_summary_profile_reads_page_cues_without_recordings(self):
        player = Mock(mode="resumido")
        player.tags.return_value = set()
        view = Presentation(self.ui, player, Mock())
        view.announce(item("edit", "Nome", inputType="text", value=""))
        view.announce(item("edit", "Mensagem", inputType="textarea", value=""))
        view.announce(item("toggle", "Receber notícias", inputType="checkbox", checked=True))
        view.announce(item("frameset", "Quadros da página"))
        view.announce(item("end", "Fim da página"))
        view.announce(item("button", "Enviar", inputType="submit"))
        view.announce(item("button", "Limpar", inputType="reset"))
        view.announce(item("button", "Fechar", disabled=True))
        view.announce(item("button", "botão"))
        view.notice("first", "Início da leitura.", interruptible=True)
        player.notice.assert_not_called()
        self.ui.write_page.assert_has_calls([call("Nome"), call("Mensagem")])
        self.ui.write.assert_has_calls([call("Quadros da página", speak=True),
                                       call("Fim da página", speak=True), call("Início da leitura.", speak=True)])
        self.ui.write_page.assert_any_call("Receber notícias. Marcado.")
        self.ui.write_page.assert_has_calls([call("Botão Enviar."), call("Botão Limpar."),
                                             call("Botão Fechar. Indisponível."), call("Botão.")])
        view.notice("back", "Voltando à página anterior.", interruptible=True)
        player.notice.assert_called_once_with("back", interruptible=True)

    def test_loading_click_uses_interruptible_pcm_and_respects_speech_and_ini(self):
        queue = Mock()
        player = SoundPlayer(SoundLibrary(ROOT), Mock(), queue=queue)
        view = Presentation(self.ui, player, Mock())
        self.ui.speaking.return_value = True
        view.loading_click()
        queue.submit.assert_not_called()
        self.ui.speaking.return_value = False
        view.loading_click()
        with wave.open(BytesIO(player.click_samples.raw), "rb") as wav:
            self.assertEqual((1, 1, 11025, 256), wav.getparams()[:4])
            self.assertEqual(bytes([128]) * 192, wav.readframes(256)[64:])
        self.assertEqual(player.click_samples, queue.submit.call_args.args[0])
        view.interrupt_audio()
        queue.submit.assert_called_with(None)
        player.configure(AudioSettings.from_dosvox(lambda section, key: "Não" if key == "CLEK" else "", 3))
        queue.reset_mock()
        view.loading_click()
        queue.submit.assert_not_called()
        player.copy_confirmation()
        queue.submit.assert_called_once_with(player.copy_samples, event="copy_link")
        with (wave.open(BytesIO(player.copy_samples.raw), "rb") as confirmation,
              wave.open(BytesIO(player.click_samples.raw), "rb") as single):
            self.assertEqual((1, 1, 11025, 807), confirmation.getparams()[:4])
            samples = single.readframes(256)
            self.assertEqual(samples + bytes([128]) * 295 + samples, confirmation.readframes(807))

    def test_shortcut_confirmation_respects_the_reading_profile_and_a_waiting_key(self):
        player = SoundPlayer(SoundLibrary(ROOT), Mock())
        self.assertFalse(player.double_click("access_key"))
        player = SoundPlayer(SoundLibrary(ROOT), Mock(), queue=Mock())
        view = Presentation(self.ui, player, Mock())
        with patch.object(player, "_play_samples", side_effect=[True, False]) as clicks, patch.object(view, "notice") as notice:
            view.access_confirmation()
            notice.assert_not_called()
            view.access_confirmation()
            notice.assert_called_once_with("ok", "Atalho encontrado.", interruptible=True)
            clicks.assert_has_calls([call(player.copy_samples, 807 / 11025, "access_key")] * 2)
            player.mode = "resumido"
            view.access_confirmation()
            self.assertEqual(2, clicks.call_count)

    def test_reading_stops_wav_and_queued_voice_when_a_key_arrives(self):
        library = SoundLibrary(ROOT)
        trace = Mock()
        path = library.lookup["somtags/plon.wav"]
        pending = Mock(side_effect=[True, True])
        player = SoundPlayer(library, trace, pending)
        with patch("sons.winsound.PlaySound") as wav:
            self.assertTrue(player.play(path, "tag", interruptible=True))
            wav.assert_has_calls([call(str(path),
                                       winsound.SND_FILENAME | winsound.SND_NODEFAULT | winsound.SND_ASYNC),
                                  call(None, 0)])
            trace.assert_called_with("audio_interrupted", file="som/Somtags/Plon.wav", event="tag")
            self.assertTrue(player.play(path, "tag", interruptible=True))
            self.assertEqual(4, wav.call_count)
            self.assertEqual(["audio_started", "audio_interrupted", "audio_started", "audio_interrupted"],
                             [event.args[0] for event in trace.call_args_list])
        pending.side_effect = None
        pending.return_value = False
        with patch("sons.winsound.PlaySound"), patch("sons.time.monotonic", side_effect=[0, 3]):
            self.assertTrue(player.play(path, "tag", interruptible=True))
            trace.assert_called_with("audio", file="som/Somtags/Plon.wav", event="tag")
        with patch("sons.winsound.PlaySound") as wav, patch("sons.time.monotonic", side_effect=[0, 3]):
            self.assertTrue(player.play(library.lookup["somtags/detalhe/pucc.wav"], "compressed", interruptible=True))
            wav.assert_called_once()
        self.ui.waiting.return_value = True
        view = Presentation(self.ui, Mock(), trace)
        view.announce(item("text", "Fala omitida depois da tecla"))
        self.ui.write.assert_not_called()

    def test_rapid_arrows_defer_speech_of_buttons_and_frames(self):
        player = Mock(mode="normal")
        player.quick_tags.return_value = True
        player.tags.return_value = set()
        view = Presentation(self.ui, player, Mock())
        view.announce(item("button", "Sobre este resultado"), rapid=True)
        view.announce(item("frame", "Quadro incorporado"), rapid=True)
        view.announce(item("separator", "Separador"), rapid=True)
        self.ui.write_page.assert_called_with("Sobre este resultado")
        self.ui.defer_navigation_text.assert_has_calls([call("Quadro incorporado"),
                                                        call("Separador")])
        self.ui.write.assert_not_called()

    def test_webvox_recordings_profiles_and_native_playback(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            tags = directory / "webtags.ini"
            tags.write_text("  ; Comentário=x\nB=Plon\nB=../proibido\nB=novo\nH=vazio\n", encoding="cp1252")
            libraries = SoundLibrary(ROOT)
            plon = libraries.lookup["somtags/plon.wav"]
            (directory / "novo.wav").write_bytes(plon.read_bytes())
            (directory / "Plon.wav").write_bytes(plon.read_bytes())
            first = libraries.notices["WBINITXT"]
            (directory / first.name).write_bytes(first.read_bytes())
            settings = AudioSettings(mode="resumido", fast=True, tags=folder, notices=folder,
                                     normal_tags=str(tags), detailed_tags=str(directory / "ausente.ini"),
                                     announce_loading=False, link_bell=False)
            library = SoundLibrary(ROOT, settings)
            trace, native = Mock(), Mock()
            player = SoundPlayer(library, trace, lambda: False, native, settings, directory)
            self.assertEqual("texto", player.next_profile())
            self.assertEqual("normal", player.next_profile())
            self.assertTrue(player.notice("first", interruptible=True))
            native.assert_called_with(str((directory / first.name).with_suffix("")))
            player.tags(["B"])
            native.assert_has_calls([call(str(directory / "Plon")), call(str(directory / "novo"))])
            self.assertEqual("som/Somtags/Plon.wav", library.relative(directory / "Plon.wav"))
            self.assertEqual(str(directory / "novo.wav"), library.relative(directory / "novo.wav"))
            with patch("sons.winsound.PlaySound") as wav:
                pucc = library.lookup["somtags/detalhe/pucc.wav"]
                self.assertTrue(player.play(pucc, "catalog"))
                self.assertEqual(directory / "0.wav", Path(wav.call_args.args[0]))
                self.assertAlmostEqual(wav_duration(pucc) / 1.5, wav_duration(directory / "0.wav"))
                self.assertEqual(directory / "0.wav", player._winmm_path(pucc))
                invalid = directory / "inválido.wav"
                invalid.write_bytes(b"cabecalho ausente")
                self.assertFalse(player.play(invalid, "catalog"))
            view = Presentation(self.ui, player, trace, settings)
            view.notice("loading", "Carregando.")
            self.ui.write.assert_called_with("Carregando.", speak=False)
            native.reset_mock()
            view.notice("contacting", "Contactando...")
            self.ui.write.assert_called_with("Contactando...", speak=False)
            native.assert_not_called()
            self.assertFalse(view.bell_links)

    def test_sound_queue_decouples_keyboard_and_preserves_audio_profile(self):
        library = SoundLibrary(ROOT)
        path = library.notices["WBINITXT"]
        submitted, result = Mock(), Event()
        played = []

        def mark(event_type, **fields):
            played.append((event_type, fields))
            if event_type == "audio_device":
                result.set()

        channel = WaveQueue(mark)
        try:
            player = SoundPlayer(library, Mock(), Mock(return_value=True),
                                 settings=AudioSettings(compact=True, fast=True), queue=submitted)
            self.assertTrue(player.play(path, "first", interruptible=True))
            sequence = channel.submit(submitted.submit.call_args_list[0].args[0], event="first")
            self.assertTrue(result.wait(1))
        finally:
            channel.close()
        self.assertEqual(["audio_started", "audio_device"], [name for name, _ in played])
        measured = played[1][1]
        self.assertEqual(sequence, measured["sequence"])
        self.assertTrue(measured["accepted"])
        self.assertGreaterEqual(measured["queue_ms"], 0)
        self.assertGreaterEqual(measured["winmm_ms"], 0)
        self.assertLess(player._samples(path)[1], wav_duration(path) / 1.5)
        with tempfile.TemporaryDirectory() as folder:
            sample = Path(folder) / "audio.wav"
            with wave.open(str(sample), "wb") as writer:
                writer.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
                writer.writeframes(b"\x00\x04" * 4140)
            self.assertIsNotNone(compact_pcm(sample, False))
            with wave.open(str(sample), "wb") as writer:
                writer.setparams((2, 2, 22050, 0, "NONE", "not compressed"))
                writer.writeframes(b"\x00\x04" * 100)
            self.assertIsNone(compact_pcm(sample, False))
            player.settings = AudioSettings(fast=True, compact=True)
            adpcm = library.lookup["somtags/detalhe/pucc.wav"]
            self.assertAlmostEqual(wav_duration(adpcm) / 1.5, player._samples(adpcm)[1])

    def test_wave_queue_replaces_sound_with_silence_or_stops_if_rejected(self):
        cue = (ROOT / "som/Somtags/Tchi.wav").read_bytes()
        for accepts_silence in (True, False):
            with self.subTest(accepts_silence=accepts_silence):
                played = []

                def play(samples, _module, _flags):
                    played.append(samples)
                    if samples is None:
                        return 1
                    if samples == cue:
                        return 1
                    with wave.open(BytesIO(samples), "rb") as silence:
                        frames = silence.readframes(silence.getnframes())
                    self.assertTrue(frames and not any(frames))
                    return accepts_silence

                commands = iter([(0, 0, None, False), (1, 0, cue, False), (2, 0, None, False), None])
                report = Mock()
                play_commands(lambda: next(commands), play, report)
                self.assertEqual(cue, played[0])
                self.assertEqual([None] if accepts_silence else [None, None], played[2:])
                report.assert_called_once()

    def test_cue_returns_only_after_winmm_and_handles_cancellation(self):
        from concurrent.interpreters import create_queue
        samples = pcm_wave(bytes(100), 1, 11025)
        api = Mock()
        device = NavigationWave()
        device.api = api
        api.waveOutOpen.return_value = 1
        self.assertFalse(device.start(samples))
        api.waveOutOpen.return_value = 0
        api.waveOutPrepareHeader.return_value = 1
        self.assertFalse(device.start(samples))
        api.waveOutPrepareHeader.return_value = 0
        api.waveOutWrite.return_value = 1
        self.assertFalse(device.start(samples))
        api.waveOutWrite.return_value = 0
        self.assertTrue(device.start(samples))
        device.header.flags = 1
        device.close()
        api.waveOutReset.assert_called_once()
        api.waveOutClose.assert_called_once()

        results, done = create_queue(3), create_queue(3)
        commands = Mock()
        commands.get_nowait.side_effect = [(1, 0, samples, False, 1), (2, 0, samples, False, 1),
                                            (3, 0, b"bad", False, 1), None]
        commands.empty.return_value = False
        def submit(header, pointer, size):
            pointer._obj.flags = int(api.waveOutWrite.call_count == 1)
            return 0
        api.waveOutWrite.reset_mock()
        api.waveOutWrite.side_effect = submit
        with (patch("audio_windows.NavigationWave", return_value=device),
              patch("audio_windows.kernel.WaitForSingleObject", return_value=0),
              patch("audio_windows.kernel.SetEvent"), patch("audio_windows.ctypes.windll.winmm.PlaySoundW", return_value=0)):
            run_wave_device(commands, 7, results, 8, done)
        channel = Mock(completed=done)
        self.assertTrue(WaveQueue.played(channel, 1))
        with self.assertRaises(RuntimeError):
            WaveQueue.played(channel, 3)
        self.assertFalse(WaveQueue.played(channel, 2))
        channel.worker.is_alive.return_value = False
        with self.assertRaises(RuntimeError):
            WaveQueue.played(channel, 2)

    def test_help_distinguishes_clearing_and_removing_a_line(self):
        view = Presentation(self.ui, Mock(), Mock())
        view.help()
        help_text = " ".join(c.args[0] for c in self.ui.write.call_args_list)
        self.assertIn("Control F1 lê a linha", help_text)
        self.assertIn("Control Y limpa a linha", help_text)
        self.assertIn("F7 remove a linha atual", help_text)
        self.assertNotIn("F11", help_text)
        self.assertIn("F12 abre o catálogo de sons", help_text)

    def test_original_help_and_cues(self):
        player = SoundPlayer(SoundLibrary(ROOT), Mock(), self.ui.waiting, queue=Mock())
        view = Presentation(self.ui, player, Mock())
        with patch.object(player, "play", return_value=True) as play:
            view.menu_help()
            expected = "01 02 03 04 05 06 07 08 09A 10 12 13 14 15 16 19".split()
            self.assertEqual(["WBAJU" + n for n in expected], [c.args[1] for c in play.call_args_list])
            for mode in ("normal", "detalhado"):
                player.mode = mode
                for kind, control, checked, expected in (("form", "", False, f"tag:{mode}:FORM"),
                        ("button", "submit", False, "button"), ("toggle", "checkbox", False, "boxunchecked"),
                        ("toggle", "checkbox", True, "boxchecked"), ("form_end", "", False, None)):
                    play.reset_mock()
                    view.announce(item(kind, "Cadastro", tags=["FORM", "/FORM"], inputType=control, checked=checked))
                    self.assertEqual([expected] if expected else [], [c.args[1] for c in play.call_args_list])
                    if kind in ("button", "toggle"):
                        label = "Botão Cadastro." if kind == "button" else "Cadastro. " + ("Marcado." if checked else "Desmarcado.")
                        self.ui.write_page.assert_called_with("Cadastro" if mode == "normal" else label)

    def test_isolated_device_accepts_latest_command_and_reports_playback(self):
        from concurrent.interpreters import create_queue, QueueEmpty

        requests, results = create_queue(1), create_queue(1)
        put_latest(requests, (1, 0, b"anterior", False))
        put_latest(requests, (2, 0, b"atual", False))
        commands = Mock()
        commands.get_nowait.side_effect = [QueueEmpty(), requests.get_nowait(), None]
        with (patch("audio_windows.kernel.WaitForSingleObject"),
              patch("audio_windows.kernel.SetEvent") as signal,
              patch("audio_windows.ctypes.windll.winmm.PlaySoundW", return_value=1) as play):
            run_wave_device(commands, 7, results, 8)
        play.assert_has_calls([call(b"atual", None, winsound.SND_MEMORY | winsound.SND_ASYNC | winsound.SND_NODEFAULT),
                               call(None, None, 0)])
        self.assertEqual(2, results.get_nowait()[0])
        signal.assert_called_once_with(8)

    def test_address_variants(self):
        self.assertEqual("http://localhost:4000/", page_address(" localhost:4000/ "))
        self.assertEqual("http://127.0.0.1:4000/", page_address("127.0.0.1:4000/"))
        self.assertEqual("https://example.test", page_address("example.test"))
        self.assertEqual("https://example.test", page_address("https://example.test"))


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        keycodes = {key: getattr(KEYS, key) for key in vars(KEYS) if not key.startswith("_")}
        keycodes.update(sintBip=Mock(), falaHora=Mock(), falaDia=Mock())
        self.dvcs = Mock(**keycodes)
        self.trace = Mock()
        with patch.dict(sys.modules, {"dvcs": self.dvcs}):
            self.ui = DvcsUI(ROOT, self.trace)
        inserted = str(ROOT / "vendor" / "dvcs")
        self.addCleanup(sys.path.remove, inserted)

    def test_keys_during_confirmation_stay_private_and_new_arrows_take_priority(self):
        self.ui.pending_key = KEYS.BAIXO
        self.dvcs.keyPressed.side_effect = [False, True, True, True, True]
        self.dvcs.dvcsLeTecla.side_effect = [b"x", b"y", KEYS.CIMA, KEYS.ESC]
        for _ in range(3):
            self.assertIsNone(self.ui.key_while_saving())
        self.trace.assert_not_called()
        self.assertEqual(KEYS.BAIXO, self.ui.key())
        self.assertTrue(self.ui.waiting())
        self.assertEqual(b"x", self.ui.field_key())
        self.assertEqual(b"y", self.ui.field_key())
        self.trace.assert_called_once_with("key", key=KEYS.BAIXO.hex())
        self.ui.pending_key = KEYS.BAIXO
        self.assertEqual(KEYS.CIMA, self.ui.key_while_saving())
        self.assertIsNone(self.ui.pending_key)
        self.assertEqual(KEYS.ESC, self.ui.key_while_saving())
        self.dvcs.keyPressed.side_effect = None
        self.dvcs.keyPressed.return_value = True
        self.dvcs.dvcsLeTecla.side_effect = [b"z"]
        self.assertIsNone(self.ui.key_while_saving())
        self.trace.reset_mock()
        self.assertEqual(b"z", self.ui.key())
        self.trace.assert_not_called()
        with patch("interface.ctypes.windll.user32.PostThreadMessageW") as post:
            self.ui.wake(None)
        post.assert_called_once_with(self.ui._thread_id, 0, 0, 0)

    def test_editor_password_and_confirmation(self):
        self.dvcs.sintEdita.return_value = ("cancelado", KEYS.ESC)
        self.assertIsNone(self.ui.edit("Texto", "inicial"))
        self.dvcs.sintEdita.assert_called_with("inicial", 1, 5, 255, True)
        self.dvcs.sintEdita.return_value = ("ignorar", KEYS.BAIXO[-1:])
        self.assertEqual("favorito", self.ui.edit("Endereço", down=lambda: "favorito"))
        self.dvcs.sintSenha.return_value = "segredo"
        self.assertEqual("segredo", self.ui.password())
        self.dvcs.dvcsLeTecla.side_effect = [b"x", b"n", KEYS.ENTER]
        self.assertFalse(self.ui.confirm("Enviar?"))
        self.assertTrue(self.ui.confirm("Enviar?"))
        self.dvcs.dvcsLeTecla.side_effect = [KEYS.BAIXO]
        self.dvcs.popupMenuSeleciona.return_value = 1
        self.assertTrue(self.ui.confirm("Enviar?"))

    def test_translates_physical_shift_digits_without_dead_keys_or_other_modifiers(self):
        for digit, translated in zip(b"123456", b"!@#$%^", strict=True):
            message = SimpleNamespace(message=0x0100, wParam=digit)
            filter_keyboard_message(message, lambda key: -1 if key == 0x10 else 0, True)
            self.assertEqual((0x0102, translated), (message.message, message.wParam))
        for active in (set(), {0x10, 0x11}, {0x10, 0x12}):
            message = SimpleNamespace(message=0x0100, wParam=ord("6"))
            filter_keyboard_message(message, lambda key: -1 if key in active else 0, True)
            self.assertEqual((0x0100, ord("6")), (message.message, message.wParam))

    def test_only_unmodified_f11_is_ignored_before_the_dvcs_sees_it(self):
        for navigating in (False, True):
            for modifier in (None, 0x10, 0x11, 0x12):
                message = SimpleNamespace(message=0x0100, wParam=0x7A)
                filter_keyboard_message(message, lambda key: -1 if key == modifier else 0, navigating)
                self.assertEqual(0 if modifier is None else 0x0100, message.message)
            for kind, key in ((0x0100, 0x7B), (0x0102, 0x7A), (0x0101, 0x7A)):
                message = SimpleNamespace(message=kind, wParam=key)
                filter_keyboard_message(message, lambda _: 0, navigating)
                self.assertEqual((kind, key), (message.message, message.wParam))

    def test_page_voice_cancels_and_falls_back_to_the_dvcs(self):
        self.ui.page_voice = voice = Mock()
        self.ui.speech = original = Mock()
        self.ui.alternative = alternate = Mock()
        self.ui.alternate_active = False
        self.ui.voice_requested = True
        self.dvcs.keyPressed.return_value = False
        self.ui.write_page("Primeiro")
        voice.start.assert_called_once_with("Primeiro", original)
        self.dvcs.sintPara.assert_called_once()
        self.dvcs.writeln.assert_called_once_with("Primeiro")
        self.assertFalse(self.ui.voice_requested)
        self.assertTrue(self.ui.speaking())

        paragraph = "Teste do parágrafo. " * 100
        self.ui.write_page(paragraph)
        voice.start.assert_called_with(paragraph, original)
        self.dvcs.writeln.assert_called_with(paragraph[:PAGE_DISPLAY_LIMIT] + "...")
        self.ui.stop_for_navigation()
        voice.cancel.assert_called_once()
        voice.start.return_value = False
        self.ui.alternate_active = True
        self.ui.defer_navigation_text("Segundo", delay=0)
        self.assertTrue(self.ui.speak_navigation_text(self.ui.deadline()))
        voice.start.assert_called_with("Segundo", alternate)
        voice.poll.assert_called_with(self.ui.speak_native, self.ui.waiting)
        self.dvcs.sintetiza.assert_called_once_with("Segundo")
        self.ui.write("Menu")
        self.dvcs.sintWriteln.assert_called_once_with("Menu")
        self.ui.stop_speech()
        self.assertEqual(3, voice.cancel.call_count)

    def test_arrows_narrate_only_the_last_item_in_a_burst(self):
        self.dvcs.keyPressed.return_value = False
        self.ui.write("Anterior")
        self.ui.stop_for_navigation()
        self.dvcs.sintPara.assert_called_once()
        with patch("interface.time.monotonic", side_effect=(1.000, 1.020)):
            self.ui.defer_navigation_text("Primeiro elo")
            self.ui.stop_for_navigation()
            self.ui.defer_navigation_text("Último elo")
        self.dvcs.sintPara.assert_called_once()
        self.assertFalse(self.ui.speak_navigation_text(1.049))
        self.assertTrue(self.ui.speak_navigation_text(1.060))
        self.dvcs.sintetiza.assert_called_once_with("Último elo")
        self.ui.stop_for_navigation()
        self.assertEqual(2, self.dvcs.sintPara.call_count)

    def test_isolated_arrow_starts_liane_without_delaying_and_repeats_coalesce(self):
        self.dvcs.keyPressed.return_value = False
        self.ui.page_voice = voice = Mock()
        self.ui.speech = SimpleNamespace(api=3)
        self.ui.alternative = SimpleNamespace(api=5)
        self.ui.alternate_active = False
        with patch("interface.time.monotonic", side_effect=[1, 1.010, 1.020, 2]):
            self.ui.defer_navigation_text("Isolada")
            self.assertTrue(self.ui.speak_navigation_text(1))
            self.ui.stop_for_navigation()
            self.ui.defer_navigation_text("Intermediária")
            self.assertFalse(self.ui.speak_navigation_text(1.019))
            self.ui.stop_for_navigation()
            self.ui.defer_navigation_text("Final")
            self.assertFalse(self.ui.speak_navigation_text(1.054))
            self.assertTrue(self.ui.speak_navigation_text(1.056))
            self.ui.alternate_active = True
            self.ui.defer_navigation_text("Voz nativa")
            self.assertFalse(self.ui.speak_navigation_text(2.01))
        self.assertEqual([call("Isolada", self.ui.speech), call("Final", self.ui.speech)], voice.start.call_args_list)

    def test_option_echo_uses_dosvox_setting_and_yields_to_typing(self):
        for option, expected in (("SIM", True), ("", True), ("Não", False), ("N", False)):
            with self.subTest(option=option):
                self.dvcs.sintAmbiente.side_effect = lambda section, key: {
                    ("DOSVOX", "ECOAROPCAO"): option, ("DOSVOX", "FALANDO"): "NÃO"
                }.get((section, key), "")
                self.dvcs.keyPressed.return_value = False
                self.dvcs.sintSoletra.reset_mock()
                with self.ui:
                    self.ui.echo_option(b"t")
                    self.dvcs.write.assert_called_with("t")
                    self.dvcs.keyPressed.return_value = True
                    self.ui.echo_option(b"n")
                self.assertEqual([call("t")] if expected else [], self.dvcs.sintSoletra.call_args_list)

    def test_liane_is_initialized_using_dosvox_ini_and_restores_the_working_directory(self):
        original = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            liane = Path(directory)
            entries = {("TRADUTOR", "VELOCIDADE"): "4", ("TRADUTOR", "SAPI"): "SIM",
                       ("SERVFALA", "TIPOSAPI"): "3", ("SERVFALA", "VOZ"): "1",
                       ("SERVFALA", "VELOCIDADE"): "7", ("SERVFALA", "TOM"): "-2",
                       ("LIANETTS", "DIR"): str(liane)}
            self.dvcs.sintAmbiente.side_effect = lambda section, key: entries.get((section, key), "")
            self.dvcs.SAPIPresente.side_effect = [False, True]
            def validate_directory(*_):
                self.assertEqual(liane, Path.cwd())
            self.dvcs.sintInic.side_effect = validate_directory
            self.dvcs.sintReinic.side_effect = validate_directory
            with self.ui:
                self.assertEqual(original, Path.cwd())
            self.dvcs.sintInic.assert_called_once_with(4, "")
            self.dvcs.sintReinic.assert_called_once_with(4, True, 3, 1, 7, -2)
            self.trace.assert_any_call("speech", configured=True, active=True, api=3, voice=1, speed=7, pitch=-2)
            self.dvcs.sintFim.assert_called_once()

    def test_liane_failure_visible_and_preserves_dosvox_defaults(self):
        values = {("TRADUTOR", "SAPI"): "sim", ("SERVFALA", "TIPOSAPI"): "3",
                  ("LIANETTS", "DIR"): str(ROOT / "pasta-liane-ausente")}
        self.dvcs.sintAmbiente.side_effect = lambda section, key: values.get((section, key), "?")
        self.dvcs.SAPIPresente.return_value = False
        with self.ui:
            self.dvcs.writeln.assert_called_once_with("A voz Liane não iniciou. Confira a pasta LIANETTS no dosvox.ini.")
        self.dvcs.sintReinic.assert_called_once_with(3, True, 3, 1, 0, 0)
        values[("SERVFALA", "TIPOSAPI")] = "5"
        values[("LIANETTS", "DIR")] = ""
        self.dvcs.writeln.reset_mock()
        with self.ui:
            self.dvcs.writeln.assert_called_once_with("A síntese configurada no dosvox.ini não foi ativada.")
        values[("TRADUTOR", "SAPI")] = "NÃO"
        self.dvcs.sintReinic.reset_mock()
        settings, active = initialize_speech(self.dvcs, ROOT / "som/Webvox")
        self.assertFalse(active)
        self.assertFalse(settings.use_sapi)
        self.assertEqual(Path(f"{os.environ.get('SystemDrive', 'C:')}/Winvox/lianetts"), settings.liane_folder)
        self.dvcs.sintReinic.assert_not_called()

    def test_webvox_level_punctuation_and_alternative_voice(self):
        values = {("TRADUTOR", "VELOCIDADE"): "2", ("TRADUTOR", "SAPI"): "S",
                  ("SERVFALA", "TIPOSAPI"): "5", ("WEBVOX", "VELOCIDADE"): "5",
                  ("WEBVOX", "FALANDOPONTUACAO"): "SIM", ("WEBVOX", "MODOFALA"): "D",
                  ("WEBVOX", "TIPOSAPI"): "5", ("WEBVOX", "VOZSAPI"): "2",
                  ("WEBVOX", "VELOCSAPI"): "-4", ("WEBVOX", "TOMSAPI"): "3",
                  ("SINTETIZADOR", "RAPIDINHO5"): "SIM"}
        self.dvcs.sintAmbiente.side_effect = lambda section, key: values.get((section, key), "")
        self.dvcs.SAPIPresente.side_effect = [True, True, True, False, True]
        self.dvcs.keyPressed.side_effect = [True, False]
        with self.ui:
            self.dvcs.sintInic.assert_called_once_with(5, "")
            self.dvcs.sintFalaPont.assert_called_once_with(True)
            self.assertTrue(self.ui.audio.fast)
            self.assertEqual("detalhado", self.ui.audio.mode)
            self.assertTrue(self.ui.play_recording(str(ROOT / "som/Somtags/Plon")))
            self.dvcs.sintSom.assert_called_once_with(str(ROOT / "som/Somtags/Plon"))
            self.ui.stop_speech()
            self.dvcs.sintPara.assert_not_called()
            self.ui.stop_speech()
            self.dvcs.sintPara.assert_called_once()
            self.assertEqual("alternative", self.ui.change_voice())
            self.assertTrue(self.ui.alternate_active)
            self.assertEqual("original", self.ui.change_voice())
            self.assertFalse(self.ui.alternate_active)
            self.assertIsNone(self.ui.change_voice())
            self.assertFalse(self.ui.alternate_active)
            self.ui.alternative = None
            self.ui.change_voice()
        self.dvcs.sintReinic.assert_has_calls([call(5, True, 5, 2, -4, 3), call(5, True, 5, 1, 0, 0)] * 2)

    def test_configure_audio_validates_and_persists_confirmed_edits(self):
        entries = {("TRADUTOR", "SAPI"): "N"}
        self.dvcs.SAPIPresente.return_value = False
        self.dvcs.sintAmbiente.side_effect = lambda section, key: entries.get((section, key), "")
        self.dvcs.sintGravaAmbiente.side_effect = lambda section, key, val: entries.update({(section, key): val})
        label = AUDIO_FIELDS[0][1]
        with self.ui:
            self.dvcs.formEdita.return_value = ({}, b"\x1b")
            self.assertIsNone(self.ui.configure_webvox())
            self.dvcs.formEdita.return_value = ({label: "9"}, b"\x1b")
            self.assertIsNone(self.ui.configure_webvox())
            self.dvcs.formEdita.return_value = ({label: "5"}, b"\x1b")
            with patch.object(self.ui, "confirm", side_effect=[False, True]):
                self.assertIsNone(self.ui.configure_webvox())
                self.assertIsNotNone(self.ui.configure_webvox())
        self.dvcs.sintReinic.assert_called_once_with(5, False, 0, 1, 0, 0)
        self.dvcs.sintGravaAmbiente.assert_called_once_with("WEBVOX", "VELOCIDADE", "5")

    def test_loading_click_setting_can_be_disabled_in_the_dvcs_form(self):
        entries = {}
        self.dvcs.sintAmbiente.side_effect = lambda section, key: entries.get((section, key), "")
        self.dvcs.sintGravaAmbiente.side_effect = lambda section, key, value: entries.update({(section, key): value})
        label = next(label for key, label, _ in AUDIO_FIELDS if key == "CLEK")
        with self.ui, patch.object(self.ui, "confirm", return_value=True):
            self.dvcs.formEdita.return_value = ({label: "X"}, b"\x1b")
            self.assertIsNone(self.ui.configure_webvox())
            self.dvcs.sintGravaAmbiente.assert_not_called()
            self.dvcs.formEdita.return_value = ({label: "n"}, b"\x1b")
            self.assertFalse(self.ui.configure_webvox().loading_click)
        self.dvcs.sintGravaAmbiente.assert_called_once_with("WEBVOX", "CLEK", "N")

    def field_keys(self, *keys, initial="", limit=None, **options):
        self.dvcs.screenSize.return_value = (80, 25)
        self.dvcs.DELETE = b"\0S"
        self.dvcs.keyPressed.return_value = False
        self.dvcs.dvcsLeTecla.side_effect = keys
        return self.ui.edit_field(initial, limit, **options)

    def test_field_word_review_and_position_follow_unsaved_edits(self):
        value = self.field_keys(KEYS.HOME, KEYS.F1, KEYS.CONTROL_F1, b"\x0b", KEYS.F1, KEYS.F1, KEYS.F1, KEYS.F1,
                                b"!", KEYS.CONTROL_F1, KEYS.ENTER, initial="ação 123 TV.")
        self.assertEqual("ação 123 TV.!", value)
        self.assertEqual([call("ação"), call("5"), call("123")], self.dvcs.sintetiza.call_args_list)
        self.assertEqual([call("TV"), call("."), call("!")], self.dvcs.sintSoletra.call_args_list)
        self.assertEqual([call("ação 123 TV."), call(value)], self.dvcs.sintWriteln.call_args_list)
        self.assertEqual(2, self.dvcs.sintBip.call_count)  # Home e F1 após a última palavra.

    def test_column_and_word_motion_with_spaces_and_punctuation(self):
        value = self.field_keys(b"\0t", b"\0s", b"\0s", b"\0s", b"\0s", b"\0s", b"\0t", b"x", KEYS.ENTER,
                                initial="um  dois. 4")
        self.assertEqual("um  xdois. 4", value)
        self.assertEqual(2, self.dvcs.sintBip.call_count)
        self.assertEqual(5, self.dvcs.sintClek.call_count)

    def test_shift_selection_replace_copy_cut_and_undo(self):
        with patch("interface.copy_to_clipboard") as copy, patch.object(self.ui, "shift_pressed", return_value=True):
            value = self.field_keys(KEYS.ESQUERDA, KEYS.ESQUERDA, b"\x03", b"x", KEYS.ENTER, initial="ação")
            self.assertEqual("açx", value)
            copy.assert_called_once_with("ão")
            self.assertEqual("abc ", self.field_keys(b"\0s", b"\x18", KEYS.ENTER, initial="abc xyz"))
            copy.assert_called_with("xyz")
            self.assertEqual("a", self.field_keys(KEYS.ESQUERDA, b"\x7f", KEYS.ENTER, initial="a😀", limit=3))
        with patch("interface.copy_to_clipboard") as copy, patch("interface.clipboard_text", return_value="a\r\nb"):
            self.assertEqual("a b", self.field_keys(b"\x00\xff", b"\x01", b"\x00\xfe", KEYS.ENTER, initial="Nome"))
            copy.assert_called_once_with("Nome")
            self.assertEqual("", self.field_keys(b"\x18", KEYS.ENTER, initial="cortar"))
            copy.side_effect = OSError()
            self.assertEqual("seguro", self.field_keys(b"\x18", KEYS.ENTER, initial="seguro"))
            self.dvcs.sintWriteln.assert_called_with("Não foi possível copiar o texto.")
            self.assertEqual("", self.field_keys(b"\x03", KEYS.ENTER))

    def test_f7_removes_first_blank_or_last_line_while_ctrl_y_leaves_a_blank(self):
        for keys, expected, removals in (
            ((KEYS.F7,), "\nFim", 1),
            ((KEYS.BAIXO, KEYS.F7), "Início\nFim", 1),
            ((KEYS.BAIXO, KEYS.BAIXO, KEYS.F7, b"x"), "Início\nx", 1),
            ((b"\x19",), "\n\nFim", 0),
            ((KEYS.F7, KEYS.F7, KEYS.F7, b"x"), "x", 3),
        ):
            with self.subTest(keys=keys):
                removed = Mock()
                self.assertEqual(expected, self.field_keys(*keys, KEYS.ESC, initial="Início\n\nFim",
                                                           line_removed=removed, insert_lines=True))
                self.assertEqual(removals, removed.call_count)

    def test_restore_only_current_line_and_word_deletion(self):
        self.assertEqual("um\n!dois\nfim", self.field_keys(KEYS.ENTER, b"\x19", b"x", b"\x15", b"!", KEYS.ESC,
                                                         line_removed=Mock(), initial="um\ndois\nfim"))
        self.assertEqual(3, self.dvcs.sintBip.call_count)
        self.assertEqual("fim", self.field_keys(KEYS.HOME, KEYS.DIREITA, b"\x7f", KEYS.ENTER, initial="um  fim"))
        self.assertEqual("", self.field_keys(b"\x7f", KEYS.ENTER))
        self.assertEqual(5, self.dvcs.sintBip.call_count)
        self.assertEqual("x😀", self.field_keys(b"\x19", b"\x15", b"x", b"y", KEYS.ENTER, initial="😀", limit=3))

    def test_secret_field_never_reads_or_copies_the_password(self):
        self.ui.open_external = Mock()
        with patch("interface.copy_to_clipboard") as copy:
            result = self.field_keys(b"z", KEYS.F1, KEYS.CONTROL_F1, b"\x0b", b"\x03", b"\x00\xff",
                                     b"\x18", b"\x1c", b"\xde", KEYS.F12, b"\0s", KEYS.ENTER, secret=True)
        self.assertEqual("z", result)
        copy.assert_not_called()
        self.ui.open_external.assert_not_called()
        self.dvcs.sintWriteln.assert_not_called()
        self.dvcs.sintSoletra.assert_not_called()
        self.dvcs.sintetiza.assert_not_called()
        self.assertEqual(["edit_start", "edit_end"], [c.args[0] for c in self.trace.call_args_list])
        self.assertIsNone(self.field_keys(b"\x19", b"\x15", KEYS.ENTER, secret=True))

    def test_field_echo_time_date_and_close_commands(self):
        self.assertEqual("xy", self.field_keys(KEYS.F4, b"x", KEYS.F4, b"y", KEYS.F8, KEYS.CONTROL_F8, b"\x02"))
        self.dvcs.sintSoletra.assert_called_once_with("y")
        self.dvcs.falaHora.assert_called_once_with()
        self.dvcs.falaDia.assert_called_once_with()
        self.assertIsNone(self.ui.pending_key)
        self.assertEqual("ok", self.field_keys(b"\xde", b"\n", initial="ok"))
        self.dvcs.sintWriteln.assert_called_with("ok")
        self.assertIsNone(self.ui.pending_key)
        self.assertEqual("", self.field_keys(KEYS.CONTROL_F9))
        self.assertEqual(KEYS.CONTROL_F9, self.ui.pending_key)
        self.ui.pending_key = None
        with patch.object(self.ui, "alt_pressed", return_value=True):
            self.assertEqual("", self.field_keys(KEYS.CONTROL_F9, KEYS.F1))
            self.dvcs.leitorDeTela.assert_called_once_with()
            self.assertEqual(KEYS.F1, self.ui.pending_key)

    def test_field_speed_changes_current_speech_only_and_escape_preserves_it(self):
        with self.ui:
            base = self.ui.speech
            self.field_keys(KEYS.CONTROL_F4, KEYS.ESC, KEYS.ESC)
            self.assertEqual(base, self.ui.speech)
            self.field_keys(KEYS.CONTROL_F4, b"2", KEYS.ESC)
            self.assertEqual(2, self.ui.speech.speed)
            self.dvcs.sintGravaAmbiente.assert_not_called()

    def test_battery_key_and_f12_respect_the_current_word(self):
        self.ui.open_external = Mock()
        with patch("interface.ctypes.windll.kernel32.GetSystemPowerStatus") as status:
            def supply(data):
                data[1], data[2] = next(replies)
                return 1
            replies = iter([(128, 0), (0, 72), (0, 255), (255, 255)])
            status.side_effect = supply
            self.field_keys(*([KEYS.CONTROL_F11] * 4), KEYS.F12, KEYS.ESC, initial="visite www.exemplo.test.")
        self.ui.open_external.assert_called_once_with("https://www.exemplo.test")
        self.dvcs.sintWriteln.assert_any_call("Bateria em 72 por cento. Fora da tomada.")
        self.field_keys(KEYS.F12, KEYS.ESC)
        self.dvcs.sintBip.assert_called_once_with()

    def test_phonetic_and_dtmf_use_recordings_and_yield_to_typing(self):
        with tempfile.TemporaryDirectory() as folder:
            self.ui.audio = SimpleNamespace(letters=folder)
            for name in ("_FON97", "dtmf_1", "dtmf_X"):
                (Path(folder) / (name + ".wav")).touch()
            with patch.object(self.ui, "alt_pressed", return_value=True), patch.object(self.ui, "wait_input"):
                self.field_keys(KEYS.HOME, KEYS.DIREITA, b"\x1c", KEYS.ESC, initial="a1,*#")
            self.assertEqual(["_FON97", "dtmf_1", "dtmf_X"],
                             [Path(c.args[0]).name for c in self.dvcs.sintSom.call_args_list])
            self.dvcs.sintSoletra.assert_not_called()
            self.dvcs.keyPressed.side_effect = [True]
            self.ui.play_digits("1")
            self.assertEqual(3, self.dvcs.sintSom.call_count)

    def test_dosvox_erase_commands_preserve_opposite_side_and_release_capacity(self):
        for key, expected, event in ((b"\x13", "xdef", "erase_left"), (b"\x04", "abcx", "erase_right"),
                                     (b"\x19", "x", "erase_line")):
            with self.subTest(key=key):
                self.ui.play_notice = Mock(return_value=True)
                value = self.field_keys(*([KEYS.ESQUERDA] * 3), key, b"x", KEYS.ENTER, initial="abcdef", limit=6)
                self.assertEqual(expected, value)
                self.assertEqual(KEYS.BAIXO, self.ui.pending_key)
                self.ui.play_notice.assert_called_once_with(event, interruptible=True)
                self.ui.pending_key = None
        self.assertEqual("xy", self.field_keys(KEYS.ESQUERDA, b"\x13", b"x", KEYS.ENTER, initial="😀y", limit=3))

    def test_erase_feedback_fallback_no_text_leak_and_cancel(self):
        self.assertIsNone(self.field_keys(KEYS.ENTER, secret=True))
        self.ui.pending_key = None
        self.assertEqual("", self.field_keys(b"k", b"\x19", KEYS.ENTER, secret=True))
        self.dvcs.sintSoletra.assert_not_called()
        self.dvcs.sintWriteln.assert_called_once_with("Campo apagado.")
        self.ui.pending_key = None
        self.assertIsNone(self.field_keys(b"\x19", KEYS.ESC, initial="preservado"))
        self.assertIsNone(self.ui.pending_key)
        self.assertEqual("", self.field_keys(b"\x13", b"\x04", b"\x19", KEYS.ENTER))
        self.assertEqual(KEYS.BAIXO, self.ui.pending_key)

    def test_multiline_feedback_reads_only_content_and_clicks_twice_on_blank_lines(self):
        original = "  Primeira  \n\n  \nÚltima"
        result = self.field_keys(KEYS.ENTER, KEYS.BAIXO, KEYS.BAIXO, KEYS.CIMA, KEYS.CIMA,
                                 KEYS.CIMA, KEYS.ESC, initial=original, line_removed=Mock())
        self.assertEqual(original, result)
        self.assertEqual([call("  Primeira  "), call("Última"), call("  Primeira  ")],
                         self.dvcs.sintWriteln.call_args_list)
        self.assertEqual(8, self.dvcs.sintClek.call_count)
        self.dvcs.sintBip.assert_not_called()

    def test_rich_editor_reads_suffix_after_split_and_clicks_when_empty(self):
        result = self.field_keys(b"a", b"b", KEYS.ESQUERDA, KEYS.ENTER, KEYS.DIREITA, KEYS.ENTER, KEYS.ESC,
                                 insert_lines=True, line_removed=Mock())
        self.assertEqual("a\nb\n", result)
        self.dvcs.sintWriteln.assert_called_once_with("b")
        self.assertEqual(4, self.dvcs.sintClek.call_count)

    def test_empty_line_does_not_delay_or_consume_pending_typing(self):
        self.dvcs.keyPressed.side_effect = [False, True, False]
        result = self.field_keys(b"x", KEYS.ESC, line_removed=Mock())
        self.assertEqual("x", result)
        self.dvcs.sintClek.assert_called_once_with()
        self.dvcs.sintSoletra.assert_called_once_with("x")
        self.dvcs.sintWriteln.assert_not_called()

    def test_enter_in_rich_editor_splits_without_replacing_the_next_paragraph(self):
        result = self.field_keys(KEYS.ESQUERDA, KEYS.ENTER, b"x", KEYS.ENTER, KEYS.ESC,
                                 initial="ab\nfinal", insert_lines=True, line_removed=Mock())
        self.assertEqual("a\nx\nb\nfinal", result)
        result = self.field_keys(KEYS.ENTER, KEYS.ESC, initial="a", limit=1, insert_lines=True, line_removed=Mock())
        self.assertEqual("a", result)
        self.dvcs.sintBip.assert_called_once()

    def test_enter_preserves_neighboring_lines_and_ctrl_y_clears_current_line(self):
        value = self.field_keys(KEYS.ENTER, b"\x19", b"x", KEYS.ENTER, KEYS.ENTER, b"y", KEYS.TAB,
                                initial="um\ndois\ntrês", line_removed=Mock())
        self.assertEqual("um\nx\ntrês\ny", value)
        self.assertIsNone(self.ui.pending_key)

    def test_address_uses_native_speech_when_recording_fails(self):
        self.dvcs.screenSize.return_value = (80, 25)
        self.dvcs.keyPressed.return_value = False
        self.dvcs.sintEdita.return_value = ("endereço", KEYS.ENTER)
        self.assertEqual("endereço", self.ui.edit("Trazer", announcement=lambda: False))
        self.dvcs.sintetiza.assert_called_once_with("Trazer")

    def test_empty_line_bounds_grow_and_shrink_without_padding(self):
        result = self.field_keys(KEYS.ESQUERDA, KEYS.DIREITA, KEYS.BACKSPACE, b"\0S",
                                 b"a", b" ", KEYS.DIREITA, KEYS.HOME, KEYS.ESQUERDA,
                                 KEYS.DIREITA, b"\0S", KEYS.END, KEYS.BACKSPACE, KEYS.DIREITA, KEYS.ENTER)
        self.assertEqual("", result)
        boundaries = [c.kwargs for c in self.trace.call_args_list if c.args[0] == "edit_boundary"]
        expected = [(0, 0)] * 4 + [(2, 2), (0, 2), (0, 2), (1, 1), (0, 0)]
        self.assertEqual([dict(position=p, length=n) for p, n in expected], boundaries)
        self.assertEqual(len(expected), self.dvcs.sintBip.call_count)
        self.assertEqual([call("a"), call(" "), call("a"), call(" "), call("a")],
                         self.dvcs.sintSoletra.call_args_list)

    def test_selection_limits_and_password_feedback(self):
        self.assertEqual("x", self.field_keys(b"\x01", b"\0S", b"x", b"z", KEYS.ENTER, limit=1, initial="a"))
        self.dvcs.sintBip.assert_called_once()
        self.dvcs.sintSoletra.assert_called_once_with("x")
        self.trace.reset_mock()
        self.assertEqual("d", self.field_keys(b"d", KEYS.DIREITA, KEYS.ENTER, secret=True))
        self.assertEqual(2, self.dvcs.sintBip.call_count)
        self.assertEqual(["edit_start", "edit_end"], [c.args[0] for c in self.trace.call_args_list])

    def test_line_limits_are_local_and_count_characters(self):
        self.field_keys(KEYS.CIMA, KEYS.END, KEYS.BAIXO, KEYS.END, KEYS.BAIXO, KEYS.ENTER, KEYS.ESC,
                        initial="😀\nxyz", line_removed=Mock(), limit=6)
        self.assertEqual(5, self.dvcs.sintBip.call_count)
        self.trace.assert_any_call("edit_boundary", position=1, length=1)
        self.trace.assert_any_call("edit_boundary", position=3, length=3)

    def test_textarea_moves_removes_and_appends_lines(self):
        removed = Mock()
        wide = "a" * 1000
        result = self.field_keys(KEYS.CIMA, KEYS.BAIXO, KEYS.F7, KEYS.ENTER, b"x", KEYS.TAB,
                                 initial=wide + "\nRemover\nÚltima  ", line_removed=removed)
        self.assertEqual(wide + "\nÚltima  \nx", result)
        removed.assert_called_once()
        self.assertEqual("", self.field_keys(KEYS.F7, KEYS.ESC, initial="Única", line_removed=removed))

    def test_inline_field_growth_cursor_arrows_and_secrets(self):
        value = self.field_keys(*([b"a"] * 513), KEYS.HOME, b"b", KEYS.DIREITA, b"\0S", KEYS.END,
                                KEYS.ESQUERDA, KEYS.BACKSPACE, b"c", KEYS.BAIXO)
        self.assertEqual("b" + "a" * 510 + "ca", value)
        self.assertEqual(KEYS.BAIXO, self.ui.pending_key)
        self.assertIsNone(self.field_keys(KEYS.ESC))
        self.dvcs.reset_mock()
        self.assertEqual("ss", self.field_keys(b"s", b"s", b"s", KEYS.CIMA, secret=True, limit=2))
        self.assertEqual(KEYS.CIMA, self.ui.pending_key)
        self.dvcs.sintSoletra.assert_not_called()
        self.assertEqual("**", self.dvcs.write.call_args.args[0])
        self.assertEqual("", self.field_keys(b"x", KEYS.ENTER, limit=0))
        with patch("interface.clipboard_text", return_value="a\r\n😀xyz"):
            self.assertEqual("a 😀", self.field_keys(b"\x01", b"\x16", KEYS.ENTER, initial="Original", limit=4))
            self.assertEqual("a\n😀", self.field_keys(b"\x16", KEYS.ESC, line_removed=Mock(), limit=4))
        buf = FieldBuffer("a\nb", 3)
        buf.change_line(1)
        buf.change_line(1, True)
        buf.insert("d")
        self.assertEqual("a\nb", buf.value())

    def test_pending_voice_in_editor_yields_to_input(self):
        self.ui.page_voice = Mock()
        self.ui.page_voice.speaking.side_effect = [True, True]
        self.dvcs.keyPressed.side_effect = [False, True]
        self.dvcs.dvcsLeTecla.return_value = b"a"
        with patch.object(self.ui, "wait_input"):
            self.assertEqual(b"a", self.ui.field_key())
        self.ui.page_voice.poll.assert_called_once()
        self.ui.page_voice.cancel.assert_called_once()

    def test_version_uses_synthesis_after_original_recording_and_respects_input(self):
        player = Mock()
        presentation = Presentation(self.ui, player, self.trace)
        self.dvcs.keyPressed.return_value = False
        self.dvcs.sintFalando.side_effect = [True, False, False]
        with patch.object(self.ui, "wait_input") as wait:
            presentation.start()
            player.notice.assert_called_once_with("start")
            self.dvcs.writeln.assert_called_once_with("Webvox 7.0")
            self.dvcs.sintetiza.assert_called_once_with("sete ponto zero")
            wait.assert_called_once()
            player.notice.return_value = False
            presentation.start()
            self.dvcs.sintetiza.assert_called_with("Webvox versão sete ponto zero")
            self.dvcs.keyPressed.return_value = True
            presentation.start()
            self.assertEqual(2, self.dvcs.sintetiza.call_count)
            self.dvcs.dvcsLeTecla.assert_not_called()

    def test_reading_options(self):
        entries = {}
        self.dvcs.sintAmbiente.side_effect = lambda section, key: entries.get(key, "")
        self.dvcs.sintGravaAmbiente.side_effect = lambda section, key, value: entries.update({key: value})
        with patch.object(self.ui, "confirm", return_value=True):
            self.dvcs.formEdita.return_value = ({"Margeador em caracteres, zero desativa": "-1"}, KEYS.ESC)
            self.ui.configure_webvox()
            self.dvcs.sintGravaAmbiente.assert_not_called()
            self.dvcs.formEdita.return_value = ({"Margeador em caracteres, zero desativa": "200",
                                              "Página inicial": "https://teste.test/A"}, KEYS.ESC)
            self.ui.configure_webvox()
            self.dvcs.sintGravaAmbiente.assert_any_call("WEBVOX", "MARGEADOR", "200")
            self.dvcs.sintGravaAmbiente.assert_any_call("WEBVOX", "PAGINAINICIAL", "https://teste.test/A")
            self.dvcs.formEdita.return_value = ({"Página inicial": ""}, KEYS.ESC)
            self.ui.configure_webvox()
            self.assertEqual("", entries["PAGINAINICIAL"])

    def test_home_page_refuses_silent_failure_and_restores_truncated_write(self):
        old = "https://www.google.com/"
        self.dvcs.sintAmbiente.side_effect = [old, old, old, "https://truncado", old]
        for address in ("https://novo.test/", "https://truncado.test/"):
            self.assertFalse(self.ui.save_home_page(address))
            self.dvcs.sintWriteln.assert_called_with("Não foi possível gravar a página inicial no dosvox.ini.")
        self.dvcs.sintGravaAmbiente.assert_called_with("WEBVOX", "PAGINAINICIAL", old)
        self.dvcs.sintGravaAmbiente.side_effect = OSError("Sem acesso")
        self.assertFalse(self.ui.save_home_page(""))
        self.dvcs.sintWriteln.assert_called_with("Sem acesso")

    def test_profile_configuration_displays_and_updates_the_active_mode(self):
        entries = {("WEBVOX", "MODOFALA"): "N"}
        self.dvcs.sintAmbiente.side_effect = lambda section, key: entries.get((section, key), "")
        self.dvcs.sintGravaAmbiente.side_effect = lambda section, key, value: entries.update({(section, key): value})
        labels = {key: label for key, label, _ in AUDIO_FIELDS}
        with self.ui, patch.object(self.ui, "confirm", return_value=True):
            self.dvcs.formEdita.return_value = ({labels["VELOCIDADE"]: "5"}, b"\x1b")
            audio = self.ui.configure_webvox(current_profile="resumido")
            self.assertEqual("resumido", audio.mode)
            self.assertEqual("N", entries[("WEBVOX", "MODOFALA")])
            self.dvcs.formEdita.return_value = ({labels["MODOFALA"]: "N"}, b"\x1b")
            audio = self.ui.configure_webvox(current_profile="resumido")
            self.assertEqual("normal", audio.mode)
            self.dvcs.formCampo.assert_any_call("", labels["MODOFALA"], "R", 1)

    def test_configure_webvox_validates_proxy_and_preserves_case_in_paths(self):
        labels = {key: label for key, label, *_ in FILE_FIELDS}
        self.dvcs.sintAmbiente.side_effect = lambda *_: ""
        owner = ROOT / "som/Webvox/Wbvelfal.wav"
        self.dvcs.formEdita.return_value = ({labels["COMPROXY"]: "sim"}, b"\x1b")
        self.ui.configure_webvox({"WBVELFAL": owner})
        self.dvcs.formCampo.assert_any_call(str(owner.resolve().with_suffix("")), AUDIO_FIELDS[0][1], "0", 1)
        self.dvcs.sintGravaAmbiente.assert_not_called()
        self.dvcs.formEdita.return_value = ({labels["COMPROXY"]: "s"}, b"\x1b")
        self.ui.configure_webvox()
        self.dvcs.sintGravaAmbiente.assert_not_called()
        fields = {labels["COMPROXY"]: "s", labels["ENDERPROXY"]: "Proxy.Example", labels["DIRDOWNLOAD"]: r"C:\My Files"}
        self.dvcs.formEdita.return_value = (fields, b"\x1b")
        with patch.object(self.ui, "confirm", return_value=True):
            self.assertIsNone(self.ui.configure_webvox())
        self.dvcs.sintGravaAmbiente.assert_has_calls([call("WEBVOX", "COMPROXY", "S"),
                                                    call("WEBVOX", "ENDERPROXY", "Proxy.Example"),
                                                    call("WEBVOX", "DIRDOWNLOAD", r"C:\My Files")])
        self.dvcs.sintReinic.assert_not_called()

    def test_language_configuration_validates_before_writing_the_ini(self):
        label = next(label for key, label, *_ in FILE_FIELDS if key == "ACCEPTLANGUAGE")
        self.dvcs.sintAmbiente.side_effect = lambda *_: ""
        self.dvcs.formEdita.return_value = ({label: "pt-BR;q=2"}, KEYS.ESC)
        with patch.object(self.ui, "confirm", return_value=True) as confirm:
            self.ui.configure_webvox()
            self.dvcs.sintGravaAmbiente.assert_not_called()
            confirm.assert_not_called()
            self.dvcs.formEdita.return_value = ({label: "fr-CA,fr;q=0.625"}, KEYS.ESC)
            self.ui.configure_webvox()
        self.dvcs.sintGravaAmbiente.assert_called_once_with("WEBVOX", "ACCEPTLANGUAGE", "fr-CA,fr;q=0.625")

    def test_inspector_spells_in_both_directions_without_invoking_the_editor(self):
        self.dvcs.screenSize.return_value = (10, 4)
        self.dvcs.dvcsLeTecla.side_effect = [KEYS.DIREITA, KEYS.DIREITA, KEYS.ESQUERDA, KEYS.END, KEYS.DIREITA,
                                             KEYS.ESQUERDA, KEYS.HOME, KEYS.F12, b"\x00r"]
        self.assertEqual(KEYS.BAIXO, self.ui.inspect_text("\x00Ação\nabcdefghijk"))
        self.assertEqual([call("A"), call("ç"), call("ç"), call("k")], self.dvcs.sintSoletra.call_args_list)
        self.dvcs.write.assert_any_call("Ação abcd")
        self.dvcs.sintEdita.assert_not_called()

    def test_inspector_reads_words_and_line_and_sounds_the_boundaries(self):
        address = "https://exemplo.test/ação-42"
        self.dvcs.screenSize.return_value = (12, 5)
        self.dvcs.dvcsLeTecla.side_effect = [KEYS.ESQUERDA, KEYS.F1, KEYS.F1, b"\x00t", b"\x00s",
                                            b"\x0b", KEYS.CONTROL_F1, b"\x03", b"\x00\xff", KEYS.END,
                                            KEYS.DIREITA, KEYS.F1, KEYS.ESQUERDA, KEYS.BACKSPACE, b"\x00w",
                                            KEYS.F1, KEYS.ESC]
        with patch("interface.copy_to_clipboard", side_effect=[None, OSError]):
            self.assertEqual(KEYS.ESC, self.ui.inspect_text(address + "   "))
        self.assertEqual([call("https"), call(":"), call("2"), call("https")], self.dvcs.sintSoletra.call_args_list)
        self.dvcs.sintetiza.assert_has_calls([call("7"), call(address)])
        self.assertEqual(5, self.dvcs.sintBip.call_count)
        self.dvcs.sintWriteln.assert_called_with("Não foi possível copiar o texto.")

    def test_inspector_f1_speaks_a_whole_word_then_advances_to_the_next(self):
        self.dvcs.screenSize.return_value = (80, 25)
        self.dvcs.dvcsLeTecla.side_effect = [KEYS.F1, KEYS.F1, KEYS.F1, b"\x00t", b"\x00s", b"\x00s", KEYS.TAB]
        self.assertEqual(KEYS.TAB, self.ui.inspect_text("Ação  rápida -42"))
        self.assertEqual([call("Ação"), call("rápida"), call("-42")], self.dvcs.sintetiza.call_args_list)
        self.dvcs.sintBip.assert_called_once()

    def test_screen_review_wraps_text_and_opens_the_dvcs_review_at_the_first_line(self):
        self.dvcs.screenSize.return_value = (13, 3)
        self.ui.review_screen(iter(["Começo do trecho", "Segunda frase", "Fora do bloco"]))
        self.assertEqual([call("Começo do"), call("trecho"), call("Segunda")], self.dvcs.write.call_args_list)
        self.dvcs.goToXY.assert_called_with(1, 1)
        self.dvcs.leitorDeTela.assert_called_once_with()

    def test_choice_limits_and_shortcuts(self):
        self.assertIsNone(self.ui.choose("Opções", []))
        self.dvcs.dvcsLeTecla.side_effect = [
            KEYS.ENTER, KEYS.ESQUERDA, KEYS.DIREITA, KEYS.END, KEYS.HOME, b"g", KEYS.ENTER,
        ]
        self.assertEqual(2, self.ui.choose("Itens", ["A", "B", "C"], limit=lambda i: i > 0, number=lambda _: 2))
        self.dvcs.dvcsLeTecla.side_effect = [KEYS.ESC]
        self.assertIsNone(self.ui.choose("Itens", ["A"]))
        self.dvcs.dvcsLeTecla.side_effect = [b"a", b"I"]
        self.assertEqual(("info", 1), self.ui.choose("Itens", ["A", "B"], 1, shortcuts={b"i": "info"}))

    def test_choice_reports_boundaries_and_invalid_keys_when_requested(self):
        self.dvcs.dvcsLeTecla.side_effect = [KEYS.CIMA, KEYS.BAIXO, KEYS.TAB, b"?", KEYS.ESC]
        feedback = Mock()
        self.assertIsNone(self.ui.choose("Itens", ["A", "B"], feedback=feedback))
        self.assertEqual([call("first"), call("last"), call("invalid")], feedback.call_args_list)

    def test_catalog_jump_and_playback_error(self):
        player = Mock()
        player.library.files = [Path("som/um.wav"), Path("som/dois.wav")]
        player.library.relative.side_effect = lambda path: path.as_posix()
        player.play.return_value = False
        ui = Mock()
        ui.edit.side_effect = ["abc", "3", "2"]

        def selection(_label, _options, index, number):
            if index != 0:
                return None
            self.assertEqual(0, number(0))
            self.assertEqual(0, number(0))
            return number(0)

        ui.choose.side_effect = selection
        SoundCatalog(ui, player)()
        player.play.assert_called_once_with(Path("som/dois.wav"), "catalog", interruptible=True)
        ui.write.assert_called_with("O Windows não conseguiu tocar este som.")


class LianeTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path("C:/Dosvox/Liane")
        self.settings = SpeechSettings(3, True, 3, 1, 7, 0, self.folder)
        self.read = Mock(return_value="")

    def test_preview_respects_wrapped_lines_and_does_not_move_or_read_fields(self):
        cursor = ReadingCursor()
        self.assertEqual([], list(cursor.following_lines("menu")))
        cursor.replace(page(item("title", "Teste"), item("text", "linha", "Azul verde", paragraph=True),
                            item("edit", "Senha", inputType="password"), item("text", "Depois")))
        cursor.set_margin(5)
        self.assertEqual([], list(cursor.following_lines("Outra mensagem")))
        self.assertEqual(["Azul", "verde"], list(cursor.following_lines("Teste")))
        self.assertEqual("Teste", cursor.current["text"])
        cursor.move(1)
        self.assertEqual(["verde"], list(cursor.following_lines("Azul")))
        self.assertEqual("Azul", cursor.current["text"])
        cursor.move(1)
        self.assertEqual([], list(cursor.following_lines("verde")))

    def test_preview_plays_only_if_selected_and_matches_voice_and_text(self):
        waves, fallback = Mock(), Mock()
        following = Mock(side_effect=[["Linha nova", "Mudou", "Ignorar"], ["Mudou"], ["Última"], ["🙂"], []])
        with patch("liane.subprocess.Popen") as process:
            process.return_value.poll.return_value = None
            voice = LianePageSpeech(self.folder, "br4", "portug", self.folder / "voz.wav",
                                    waves, following_lines=following)
        try:
            voice.render = Mock(side_effect=lambda text, pars: ((text, pars), 2))
            self.assertTrue(voice.start("Título", self.settings))
            prepared, changed = voice.previews.values()
            changed.result(timeout=2)
            self.assertEqual(3, voice.render.call_count)
            waves.submit.assert_not_called()
            voice.poll(fallback, lambda: False)
            waves.submit.assert_called_once_with(("Título", (85, 50)), event="liane", duration=2)
            voice.cancel()
            self.assertTrue(voice.start("Linha nova", self.settings))
            self.assertIs(voice.request[1], prepared)
            voice.poll(fallback, lambda: False)
            waves.submit.assert_called_with(("Linha nova", (85, 50)), event="liane", duration=2)
            self.assertIs(voice.previews["Mudou", (85, 50)], changed)
            self.assertTrue(voice.start("Novo texto", self.settings))
            self.assertIsNot(voice.request[1], changed)
            changed = voice.previews["Última", (85, 50)]
            self.assertTrue(voice.start("Última", replace(self.settings, rate=5)))
            self.assertIsNot(voice.request[1], changed)
            self.assertFalse(voice.previews)
            self.assertTrue(voice.start("Fim", self.settings))
            self.assertFalse(voice.previews)
            fallback.assert_not_called()
        finally:
            voice.close()

    def test_early_interruption_uses_second_line_with_no_extra_synthesis(self):
        waves = Mock()
        long_line = "Leitura longa. " * 120
        following = Mock(side_effect=[[long_line, "Destino"], ["Destino", "Destino"], [" "]])
        with patch("liane.subprocess.Popen") as process:
            process.return_value.poll.return_value = None
            voice = LianePageSpeech(self.folder, "br4", "portug", self.folder / "voz.wav",
                                    waves, following_lines=following)
        try:
            voice.render = Mock(side_effect=lambda text, pars: (text, 1))
            self.assertTrue(voice.start("Título", self.settings))
            target = voice.previews["Destino", (85, 50)]
            target.result(timeout=2)
            self.assertTrue(voice.start(long_line, self.settings))
            self.assertEqual([target], list(voice.previews.values()))
            self.assertTrue(voice.start("Destino", self.settings))
            self.assertIs(target, voice.request[1])
            self.assertEqual(3, voice.render.call_count)
            self.assertFalse(voice.previews)
            voice.poll(Mock(), lambda: False)
            waves.submit.assert_called_once_with("Destino", event="liane", duration=1)
        finally:
            voice.close()

    def test_fragments_prefer_punctuation_and_limit_long_words(self):
        first = " Frase" * 35 + "."
        second = "fragmento " * 30
        fragments = list(speech_fragments(first + " " + second))
        self.assertEqual(first.strip(), fragments[0])
        self.assertEqual(second.strip(), fragments[1])
        self.assertEqual(["x" * FRAGMENT_LENGTH, "xxx"], list(speech_fragments("x" * (FRAGMENT_LENGTH + 3))))
        self.assertEqual([], list(speech_fragments(" ")))

    def test_prefetch_waits_for_current_fragment_to_finish_and_keeps_full_fallback(self):
        waves, fallback = Mock(), Mock()
        time_now = Mock(return_value=50)
        key_waiting = Mock(return_value=False)
        body = b"pcm"
        first = "Começa agora. " * 22
        middle = "Continua depois. " * 18
        last = "O trecho final continua."
        with patch("liane.subprocess.Popen") as start, patch("liane.monotonic", time_now):
            start.return_value.poll.return_value = None
            voice = LianePageSpeech(self.folder, "br4", "portug", self.folder / "voz.wav", waves)
            try:
                with patch.object(voice, "render", side_effect=[(body, 2), OSError()]) as render:
                    self.assertFalse(voice.start("  ", self.settings))
                    self.assertTrue(voice.start(first + middle + last, self.settings))
                    voice.request[1].result(timeout=2)
                    voice.poll(fallback, key_waiting)
                    waves.submit.assert_called_once_with(body, event="liane", duration=2)
                    with self.assertRaises(OSError):
                        voice.request[1].result(timeout=2)
                    voice.poll(fallback, key_waiting)
                    fallback.assert_not_called()
                    self.assertTrue(voice.speaking())
                    time_now.return_value = 52
                    voice.poll(fallback, key_waiting)
                    fallback.assert_called_once_with(middle + last)
                    render.assert_has_calls([call(first.strip(), (85, 50)), call(middle.strip(), (85, 50))])
                    self.assertFalse(voice.speaking())
            finally:
                voice.close()

    def test_parameters_and_unsupported_installation(self):
        self.assertEqual((85, 50), voice_parameters(self.settings))
        for change in ({"api": 5}, {"voice": 2}, {"rate": 20}, {"pitch": -11}, {"use_sapi": False}):
            self.assertIsNone(voice_parameters(replace(self.settings, **change)))
        output = Mock()
        with patch("liane.sys.maxsize", 2**31 - 1), patch.object(Path, "read_bytes") as read:
            read.side_effect = FileNotFoundError()
            self.assertIsNone(LianePageSpeech.from_dosvox(self.settings, self.read, output, Mock()))
            self.assertIsNone(LianePageSpeech.from_dosvox(replace(self.settings, api=5), self.read, output, Mock()))
            read.side_effect = None
            read.return_value = b"dll desconhecida"
            self.assertIsNone(LianePageSpeech.from_dosvox(self.settings, self.read, output, Mock()))
            with patch("liane.LIBRARY_SHA256", sha256(b"dll desconhecida").hexdigest()), patch("liane.subprocess.Popen"):
                renderer = LianePageSpeech.from_dosvox(replace(self.settings, api=5), self.read, output, Mock(),
                                                      alternative=self.settings)
                self.assertIsNotNone(renderer)
                renderer.close()

    def test_child_applies_settings_and_recovers_after_invalid_text(self):
        folder = self.folder
        target = folder / "voz.wav"
        body = pcm_wave(bytes(3200), 2, 16000)
        with (patch("liane.os.add_dll_directory", return_value=nullcontext()),
              patch("liane.ctypes.WinDLL") as load, patch.object(Path, "is_file", return_value=True),
              patch.object(Path, "read_bytes", return_value=body)):
            library = load.return_value
            library.lianeTTS_open.side_effect = [True, False, True]
            library.lianeTTS_speak.side_effect = [True, False]
            responses = BytesIO()
            requests = [b'["Pagina", 70, 55]', b"%%%", b'["Pagina", 70, 55]', b'["Pagina", 70, 55]']
            serve(folder, "br4", "portug", target, requests, responses)
            self.assertEqual(struct.pack("<I", len(body)) + body + bytes(12), responses.getvalue())
            library.lianeTTS_config.assert_has_calls([call(70, 55), call(70, 55)])
            self.assertEqual(2, library.lianeTTS_close.call_count)
            library.lianeTTS_setOutputFile.assert_called_with(str(target).encode("mbcs"))

    def test_cancels_running_generation_and_stops_playback_without_awaiting(self):
        body = pcm_wave(bytes(64000), 2, 16000)
        waves, fallback = Mock(), Mock()
        key_waiting = Mock(return_value=False)
        with patch("liane.subprocess.Popen") as start:
            process = start.return_value
            process.poll.return_value = None
            done = Event()
            renderer = LianePageSpeech(self.folder, "br4", "portug", self.folder / "voz.wav", waves,
                                       wake=lambda _job: done.set())
        try:
            process.stdin = BytesIO()
            process.stdout = BytesIO(struct.pack("<I", len(body)) + body)
            self.assertFalse(renderer.start("🙂", self.settings))
            self.assertFalse(renderer.start("outra", replace(self.settings, api=5)))
            self.assertTrue(renderer.start("Boa tarde", self.settings))
            self.assertTrue(done.wait(2))
            renderer.request[1].result(timeout=2)
            self.assertTrue(renderer.speaking())
            renderer.poll(fallback, key_waiting)
            waves.submit.assert_called_once_with(body, event="liane", duration=2)
            self.assertTrue(renderer.speaking())
            renderer.cancel()
            waves.submit.assert_called_with(None, event="liane")
            self.assertFalse(renderer.speaking())

            old_job = Future()
            old_job.set_running_or_notify_cancel()
            renderer.request = "cancelado", old_job
            renderer.poll(fallback, key_waiting)
            renderer.cancel()
            old_job.set_result((body, 2))
            renderer.poll(fallback, key_waiting)
            self.assertEqual(2, waves.submit.call_count)

            renderer.request = "fora da seleção", old_job
            key_waiting.return_value = True
            renderer.poll(fallback, key_waiting)
            self.assertEqual(2, waves.submit.call_count)
            key_waiting.return_value = False

            process.stdout = BytesIO(b"")
            renderer.start("sem saída", self.settings)
            with self.assertRaisesRegex(OSError, "encerrado"):
                renderer.request[1].result(timeout=2)
            renderer.poll(fallback, key_waiting)
            fallback.assert_called_once_with("sem saída")
        finally:
            renderer.close()
        process.terminate.assert_called_once()


class PreferenceTests(unittest.TestCase):
    def test_request_language_retains_weights_and_recovers_from_invalid_ini(self):
        announce = Mock()
        self.assertEqual("fr-CA,fr;q=0.625,*;q=0.1", request_language(lambda *_: " fr-CA, fr;q=0.625, *;q=0.1 ", announce))
        self.assertEqual(DEFAULT_HTTP_LANGUAGE, request_language(lambda *_: "", announce))
        announce.assert_not_called()
        for invalid in ("en\r\nX-Test: sim", "fr;q=1.1", "fr;q=0.5555", "fr,,en", "fr," * 100 + "en"):
            with self.subTest(invalid=invalid):
                self.assertEqual(DEFAULT_HTTP_LANGUAGE, request_language(lambda *_: invalid, announce))
        self.assertEqual(5, announce.call_count)

    def test_proxy_applies_only_when_configured_and_reads_bypass_lists(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            announce = Mock()
            ini = {"COMPROXY": "N", "ENDERPROXY": "proxy.exemplo", "PORTAPROXY": "8080"}
            read = lambda _, key: ini.get(key, "")
            self.assertIsNone(proxy_capability(read, directory, announce))
            ini.update(COMPROXY="S", SITESSEMPROXY='"sem proxy.ini"')
            self.assertEqual({"proxyType": "manual", "httpProxy": "proxy.exemplo:8080", "sslProxy": "proxy.exemplo:8080"},
                             proxy_capability(read, directory, announce))
            announce.assert_called_once_with("Não foi possível ler o arquivo de sites sem proxy.")
            path = directory / "sem proxy.ini"
            path.write_bytes("[SemProxy]\n; Escritório\n# Linhas ignoradas\n\n*.intranet.test\nlocalhost\n".encode("cp1252"))
            self.assertEqual(["*.intranet.test", "localhost"], proxy_capability(read, directory, announce)["noProxy"])
            path.write_bytes("localhost\n".encode("utf-8-sig"))
            self.assertEqual(["localhost"], proxy_capability(read, directory, announce)["noProxy"])
            ini["PORTAPROXY"] = "65536"
            self.assertIsNone(proxy_capability(read, directory, announce))
            announce.assert_called_with("Confira o endereço e a porta do proxy HTTP. Usando a configuração de rede do Windows.")
            self.assertEqual("[::1]:80", proxy_endpoint("[::1]", ""))
            self.assertEqual("xn--servio-0ua.test:80", proxy_endpoint("serviço.test", "80"))
            for host in ("", "http://proxy.test", "proxy.test:80", "conta@proxy.test"):
                with self.assertRaisesRegex(ValueError, "porta do proxy"):
                    proxy_endpoint(host, "80")

    def test_editor_falls_back_to_dosvox_and_expands_configured_path(self):
        settings = {("DOSVOX", "MINIED"): "DosEditor.exe"}
        read = lambda section, key: settings.get((section, key), "")
        self.assertEqual("DosEditor.exe", editor_command(read))
        settings.clear()
        self.assertEqual("notepad.exe", editor_command(read))
        settings[("WEBVOX", "EDITOR")] = '"%WEBVOX_EDITOR_TEST%"'
        with patch.dict(os.environ, {"WEBVOX_EDITOR_TEST": "C:/Editor Preferido.exe"}):
            self.assertEqual("C:/Editor Preferido.exe", editor_command(read))


class BookmarkTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.original = self.root / "ORIGEM.ini"
        self.original.write_text("; Comentário\nhttps://exemplo.test/?a=um&b=dois=Página\ninadequado\n", encoding="cp1252")
        self.store = BookmarkStore(self.root / "perfil/favoritos.sqlite3", self.original)
        self.ui = Mock(dvcs=Mock(**{**vars(KEYS), "sintBip": Mock(), "falaHora": Mock(), "falaDia": Mock()}))
        self.presentation = Mock()
        self.menu = BookmarkMenu(self.store, self.ui, self.presentation)
        self.default = "Páginas selecionadas"

    def test_store_persists_legacy_entries_catalogs_and_preference(self):
        self.assertEqual([("https://exemplo.test/?a=um&b=dois", "Página")], legacy_bookmarks(self.original))
        edited = self.root / "editada.ini"
        edited.write_bytes("https://exemplo.test=Notícia\n".encode("cp1252"))
        self.assertEqual([("https://exemplo.test", "Notícia")], legacy_bookmarks(edited, edited=True))
        self.assertEqual([self.default], self.store.catalogs())
        self.assertEqual("Página", self.store.entries(self.default)[0][2])
        self.store.create("Estudo")
        self.store.add("Estudo", "https://exemplo.test/novo", "Material")
        self.assertFalse(self.store.rename("Estudo", self.default))
        self.assertTrue(self.store.rename("Estudo", "Consultas"))
        self.assertEqual("Material", self.store.entries("Consultas")[0][2])
        self.assertEqual("", self.store.preferred())
        self.store.set_preferred("https://exemplo.test/novo")
        reopened = BookmarkStore(self.store.database, self.original)
        self.assertEqual("https://exemplo.test/novo", reopened.preferred())
        reopened.delete("Consultas")
        self.assertEqual([], self.store.entries("Consultas"))
        entry = self.store.entries(self.default)[0][0]
        self.store.remove(entry)
        self.assertEqual([], self.store.entries(self.default))

    def test_imports_dosvox_index_selection_and_preferred_file_once(self):
        catalogs = self.root / "catálogos"
        catalogs.mkdir()
        (catalogs / "lista.ini").write_text(
            "; Comentário=ignorar\nInválida\nCatálogo=\"páginas=de pesquisa.ini\"\nVazio=sem páginas.ini\n"
            "Pendente=pendente.ini\nSem arquivo=\n", encoding="cp1252")
        source = catalogs / "páginas=de pesquisa.ini"
        source.write_text("https://exemplo.test/?a=um&b=dois=Notícia\n", encoding="cp1252")
        (catalogs / "sem páginas.ini").write_bytes(b"")
        (self.root / "seleção.ini").write_text("https://exemplo.test/inicial=Minha seleção\n", encoding="utf-8-sig")
        ini = {"ARQWEBCATAL": '"catálogos/lista.ini"', "ARQWEBSELEC": ' "seleção.ini" ', "PREFERIDA": '"início local.html"'}
        profile = DosvoxBookmarks(self.root, lambda _, key: ini.get(key, ""), Mock())
        self.menu.import_dosvox(profile)
        self.assertEqual(["Catálogo", "Pendente", self.default, "Vazio"], self.store.catalogs())
        self.assertEqual([("https://exemplo.test/inicial", "Minha seleção")],
                         [entry[1:] for entry in self.store.entries(self.default)])
        self.assertEqual([("https://exemplo.test/?a=um&b=dois", "Notícia")],
                         [entry[1:] for entry in self.store.entries("Catálogo")])
        self.assertEqual((self.root / "início local.html").as_uri(), self.menu.preferred())
        self.store.set_preferred("")
        self.store.delete("Catálogo")
        (catalogs / "pendente.ini").write_bytes(b"https://exemplo.test/pendente=Disponivel\n")
        self.menu.import_dosvox(profile)
        self.assertEqual({self.default, "Pendente", "Vazio"}, set(self.store.catalogs()))
        self.assertEqual("", self.menu.preferred())
        profile.trace.assert_not_called()

    def test_merges_into_existing_profile_and_reports_unreadable_legacy_files(self):
        original_id = self.store.entries(self.default)[0][0]
        self.store.set_preferred("https://exemplo.test/moderno")
        (self.root / "webselec.ini").write_bytes(b"https://exemplo.test/legado=Consulta\n")
        (self.root / "webcatal.ini").write_bytes(b"Invalido=quebrado.ini\n")
        (self.root / "quebrado.ini").write_bytes(b"\xef\xbb\xbf\xff")
        profile = DosvoxBookmarks(self.root, lambda _, key: "exemplo.test" if key == "PREFERIDA" else "", Mock())
        self.menu.import_dosvox(profile)
        self.assertEqual(["Invalido", self.default], self.store.catalogs())
        self.assertEqual([(original_id, "https://exemplo.test/?a=um&b=dois", "Página"),
                          (original_id + 1, "https://exemplo.test/legado", "Consulta")], self.store.entries(self.default))
        self.assertEqual("https://exemplo.test/moderno", self.store.preferred())
        self.assertEqual("exemplo.test", profile.preferred())
        profile.trace.assert_called_once_with("catalog_import_error", error="UnicodeDecodeError")
        error = OSError("Banco indisponível")
        with patch.object(self.store, "import_dosvox", side_effect=error):
            self.menu.import_dosvox(profile)
        self.presentation.notice.assert_called_with("write_error", "Problema no catálogo de páginas selecionadas.")

    def keys(self, *keys, inputs=(), manage=False, current=None):
        self.ui.key.side_effect = keys
        self.ui.dvcs.sintReadln.side_effect = inputs
        navigate = Mock(return_value="loading")
        self.menu.open(current, navigate, manage=manage)
        self.ui.choose.assert_not_called()
        return navigate

    def notices(self):
        return [c.args[0] for c in self.presentation.notice.call_args_list]

    def said(self):
        return [c.args[0] for c in self.ui.write.call_args_list]

    def test_index_absent_empty_and_explicit_order(self):
        self.assertIsNone(self.store.index())
        self.keys(KEYS.ESC)
        self.assertEqual(["browse_or_add"], self.notices())
        index = self.root / "webcatal.ini"
        index.write_text("", encoding="cp1252")
        profile = DosvoxBookmarks(self.root, lambda *_: "", Mock())
        self.menu.import_dosvox(profile)
        self.assertEqual([], self.store.index())
        self.keys(KEYS.ENTER, b"a", b"e", b"x", KEYS.CIMA, KEYS.BAIXO, KEYS.ESC)
        self.assertEqual(["catalogs_empty", "catalog_no_selection", "catalog_continue",
                          "no_catalog", "catalog_continue", "catalog_continue", "catalog_invalid",
                          "catalog_continue", "catalog_first", "catalog_last"], self.notices()[1:])
        self.assertFalse(self.said())
        self.keys(b"c", b"c", b"c", b"c", KEYS.ESC, inputs=["Zulu", "Água", "Água", ""])
        self.assertEqual(["Água", "Zulu"], self.store.index())
        self.assertIn("Já existe um catálogo com esse nome.", self.said())
        self.keys(KEYS.BAIXO, KEYS.ENTER, b"f", KEYS.ESC)
        self.assertIn("empty_catalog", self.notices())

    def test_index_order_follows_webcatal_until_creation(self):
        (self.root / "webcatal.ini").write_text("Zona=ORIGEM.ini\nÁgua=a.ini\n", encoding="cp1252")
        self.menu.import_dosvox(DosvoxBookmarks(self.root, lambda *_: "", Mock()))
        self.assertEqual(["Zona", "Água"], self.store.index())
        self.store.create("Casa")
        self.assertEqual(["Água", "Casa", "Zona"], self.store.index())
        for i in range(26):
            self.store.create(f"Novo {i}")
        self.assertEqual(29, len(self.store.index()))

    def test_catalog_creation_import_rename_delete_and_errors(self):
        imported = self.root / "Importadas.ini"
        imported.write_bytes(self.original.read_bytes())
        self.ui.edit.side_effect = [str(imported), str(imported), "Leitura", "Consultas", ""]
        self.keys(b"C", KEYS.INSERT, KEYS.INSERT, KEYS.BAIXO, KEYS.F2, KEYS.F2, KEYS.F2,
                  b"r", b"n", b"a", b"s", KEYS.ESC, inputs=[" Leitura "], manage=True)
        self.assertEqual(["Leitura", self.default], self.store.catalogs())
        self.assertIn("catalog_created", self.notices())
        self.assertEqual(1, self.notices().count("catalog_deleted"))
        self.assertIn("Já existe um catálogo com esse nome.", self.said())
        self.ui.edit.side_effect = [str(self.root / "ausente.ini")]
        self.keys(KEYS.INSERT)
        self.assertEqual("write_error", self.notices()[-1])
        blank = self.root / "Vazias.ini"
        blank.write_bytes(b"; Nenhuma\n")
        self.ui.edit.side_effect = ["", str(blank)]
        self.keys(KEYS.INSERT, KEYS.INSERT, KEYS.ESC)
        self.assertEqual("empty_catalog", self.notices()[-1])
        with patch.object(self.store, "options", side_effect=sqlite3.OperationalError("Erro")):
            self.assertIsNone(self.menu.browse())
        self.assertEqual("write_error", self.notices()[-1])

    def test_catalog_navigation_exact_speech_and_resume(self):
        self.store.create("Arquivo", [("exemplo.test", "Exemplo")])
        nav = self.keys(KEYS.CIMA, KEYS.BAIXO, KEYS.BAIXO, KEYS.BAIXO, KEYS.CIMA, KEYS.CIMA,
                        KEYS.F1, b"t", KEYS.ENTER, b"f", KEYS.BAIXO, b"T")
        nav.assert_called_once_with("http://exemplo.test")
        self.assertEqual(["Arquivo", self.default, self.default, "Arquivo", "2", "Exemplo"], self.said())
        self.assertEqual(["choose_catalog", "catalog_first", "catalog_last", "catalog_help",
                          "catalog_help_delete", "catalog_help_create", "catalog_help_edit", "catalog_help_count",
                          "catalog_help_open", "catalog_help_arrows", "catalog_count_begin", "catalog_count_end",
                          "catalog_continue", "browse_or_add", "browse_catalog"], self.notices())
        self.assertTrue(self.menu.resume_pending)
        with patch.object(self.menu, "edit_catalog") as edit:
            self.keys(b"e", KEYS.ESC)
            edit.assert_called_once_with("Arquivo")
        self.assertFalse(self.menu.resume_pending)
        self.assertEqual(["catalog_continue", "catalog_continue"], self.notices()[-2:])
        self.ui.edit.return_value = "Atualizado"
        self.keys(KEYS.BAIXO, KEYS.F2, KEYS.ESC)
        self.assertEqual("Atualizado", self.menu.browser.catalog)
        self.keys(KEYS.BAIXO, b"r", b"S", KEYS.ESC)
        self.assertEqual(self.default, self.menu.browser.catalog)

    def test_direct_add_blank_cancel_and_remove(self):
        self.keys(b"a", inputs=[""])
        self.assertEqual(["browse_or_add", "no_page", "bookmark_address", "cancel"], self.notices())
        self.keys(b"a", inputs=[""], current=page(item("title", "Título")))
        self.assertEqual(["browse_or_add", "bookmark_comment", "cancel"], self.notices()[-3:])
        self.keys(b"a", inputs=[" local.test/pagina ", " Nova página "])
        self.assertEqual(("local.test/pagina", "Nova página"), self.store.entries(self.default)[1][1:])
        self.assertEqual(["browse_or_add", "no_page", "bookmark_address", "bookmark_comment"], self.notices()[-4:])
        nav = self.keys(b"F", KEYS.BAIXO, b"a", KEYS.ENTER, b"R", b"n", KEYS.F7, b"s", b"i", KEYS.ENTER)
        nav.assert_called_once_with("http://local.test/pagina")
        self.assertEqual(["delete_confirm", "ok", "delete_confirm", "ok", "delete_confirm", "bookmark_removed"],
                         self.notices()[-6:])
        self.keys(b"f", KEYS.PAGEDOWN, b"a", b"s")
        self.assertEqual("empty_catalog", self.notices()[-1])
        self.assertEqual([], self.store.entries(self.default))

    def test_browse_boundaries_and_review(self):
        self.store.add(self.default, "endereco", "Final")
        self.keys(b"f", KEYS.CIMA, KEYS.ESQUERDA, KEYS.DIREITA, b"\x00s", b"\x00t", b"i", KEYS.ENTER,
                  KEYS.BAIXO, KEYS.PAGEDOWN, KEYS.BAIXO, KEYS.BAIXO, KEYS.ENTER, KEYS.CIMA,
                  KEYS.ESQUERDA, KEYS.DIREITA, b"\x00s", b"\x00t", b"i", KEYS.PAGEUP, KEYS.ESC)
        self.assertEqual(4, self.ui.dvcs.sintClek.call_count)
        self.assertEqual(4, self.ui.dvcs.sintBip.call_count)
        self.assertEqual(["Página", "Final", "Final", "endereco", "Página"], self.said())
        self.assertEqual([call("Final"), call("endereco")], self.ui.speak_native.call_args_list)
        self.ui.spell.assert_has_calls([call("Final"), call("endereco")])
        self.assertEqual(["browse_or_add", "browse_catalog"], self.notices())

    def test_g_search_and_next_use_exact_positions(self):
        self.store.add(self.default, "endereco", "Outra página")
        self.keys(b"f", b"g", b"g", b"g", b"g", KEYS.F5, KEYS.CONTROL_F5, KEYS.CONTROL_F5, KEYS.ESC,
                  inputs=["", "abc", "3", "1", "PÁGINA"])
        self.assertEqual(["Digite o número da página selecionada."] * 2 + ["Página inexistente",
            "Digite o número da página selecionada.", "Página inexistente", "Digite o número da página selecionada.",
            "Página", "Página", "Outra página"], self.said())
        self.assertEqual(["browse_or_add", "browse_catalog", "cancel", "find_prompt", "find_missing"], self.notices())
        self.assertEqual("página", self.menu.search_term)
        self.menu.search_term = "outra"
        self.keys(b"f", KEYS.CONTROL_F5, KEYS.F5, KEYS.ESC, inputs=[""])
        self.assertEqual("Outra página", self.said()[-1])
        self.assertEqual("", self.menu.search_term)

    def test_choice_by_arrow_and_local_path(self):
        self.ui.popup.side_effect = [0, 1, None]
        self.keys(KEYS.F8, KEYS.CONTROL_F8, b"\xde", KEYS.CIMA, KEYS.BAIXO, b"a", KEYS.BAIXO, KEYS.ESC)
        self.ui.dvcs.falaHora.assert_called_once()
        self.assertEqual(1, len(self.store.entries(self.default)))
        self.keys(KEYS.BAIXO)
        self.store.add(self.default, str(self.original), "Local")
        self.keys(b"f", KEYS.PAGEDOWN, KEYS.ENTER).assert_called_once_with(self.original.as_uri())

    def test_editor_streams_unicode_waits_and_rejects_partial_changes(self):
        self.store.add(self.default, "https://example.test", "Letras 日本")
        with patch("favoritos.subprocess.Popen") as launch:
            process = launch.return_value.__enter__.return_value
            process.poll.side_effect = [None, None, 0]
            process.wait.side_effect = [subprocess.TimeoutExpired("editor", .05), 0]
            self.menu.edit_catalog(self.default)
            self.assertEqual(2, process.wait.call_count)
            self.assertIn("日本", Path(launch.call_args.args[0][1]).read_text(encoding="utf-8-sig"))
        self.menu.edit_process = lambda args: Path(args[1]).write_text("https://a.test=Água\ninválida\n", encoding="utf8")
        self.menu.edit_catalog(self.default)
        self.assertEqual(["Página", "Letras 日本"], [e[2] for e in self.store.entries(self.default)])
        self.assertEqual("write_error", self.notices()[-1])
        self.keys(b"f", KEYS.BAIXO, b"a", KEYS.ESC)
        self.assertEqual("ok", self.notices()[-1])
        self.assertEqual(2, len(self.store.entries(self.default)))

    def test_catalog_edit_preserves_title_equals_and_handles_concurrent_change(self):
        self.store.add(self.default, "https://exemplo.test/?x=um&y=dois", "Um = dois")
        self.ui.dvcs.sintAmbiente.return_value = '"C:/Editor de teste/editar.exe"'
        self.ui.confirm.return_value = True

        def edit(arguments):
            self.assertEqual("C:/Editor de teste/editar.exe", arguments[0])
            file = Path(arguments[1])
            contents = file.read_text(encoding="cp1252")
            self.assertIn("?x=um&y=dois\tUm = dois", contents)
            file.write_text(contents + "https://site.test/novo=Nova página\n", encoding="utf-8-sig")

        self.menu.edit_process = edit
        self.menu.edit_catalog(self.default)
        self.assertEqual(["Página", "Um = dois", "Nova página"],
                         [title for _, _, title in self.store.entries(self.default)])

        def concurrent_change(arguments):
            self.store.add(self.default, "https://outro.test/", "Outra instância")
            Path(arguments[1]).write_text("https://site.test/troca=Troca\n", encoding="cp1252")

        self.menu.edit_process = concurrent_change
        self.menu.edit_catalog(self.default)
        self.assertEqual("Outra instância", self.store.entries(self.default)[-1][2])
        self.assertEqual("write_error", self.presentation.notice.call_args.args[0])

    def test_catalog_external_and_invalid_or_cancelled_catalog_draft(self):
        self.menu.browser.external = Mock()
        self.keys(b"f", KEYS.BAIXO, b"\n", KEYS.ESC)
        self.menu.browser.external.assert_called_once_with("https://exemplo.test/?a=um&b=dois")
        self.assertEqual(["Página", "Página"], self.said())
        self.ui.dvcs.sintAmbiente.return_value = ""
        self.menu.edit_process = Mock(side_effect=OSError("editor indisponível"))
        self.menu.edit_catalog(self.default)
        self.assertEqual("editor_error", self.presentation.notice.call_args.args[0])
        self.menu.edit_process = Mock()
        self.menu.edit_catalog(self.default)
        self.ui.confirm.assert_not_called()
        self.menu.edit_process = lambda arguments: Path(arguments[1]).write_text("linha inválida", encoding="utf-8")
        self.menu.edit_catalog(self.default)
        self.assertEqual("write_error", self.presentation.notice.call_args.args[0])
        self.menu.edit_process = lambda arguments: Path(arguments[1]).write_text("", encoding="utf-8")
        self.ui.confirm.side_effect = [False, True]
        self.menu.edit_catalog(self.default)
        self.assertEqual(1, len(self.store.entries(self.default)))
        self.menu.edit_catalog(self.default)
        self.assertFalse(self.store.entries(self.default))

    def test_preference_uses_current_address_and_handles_failed_writes(self):
        self.ui.edit.return_value = " https://exemplo.test/nova "
        self.assertTrue(self.menu.set_preferred(page(item("title", "Página"))))
        self.ui.edit.assert_called_with("Edite a página inicial. Deixe vazio para iniciar pelo menu.", "https://example.test/")
        self.ui.save_home_page.assert_called_once_with("https://exemplo.test/nova")
        self.assertEqual("https://exemplo.test/nova", self.menu.preferred())
        self.ui.save_home_page.reset_mock()
        self.presentation.notice.reset_mock()
        self.ui.edit.return_value = None
        self.assertFalse(self.menu.set_preferred(None))
        self.ui.save_home_page.assert_not_called()
        self.ui.edit.return_value = "outro.test"
        self.ui.save_home_page.return_value = False
        self.assertFalse(self.menu.set_preferred(None))
        self.presentation.notice.assert_not_called()
        self.assertEqual("https://exemplo.test/nova", self.menu.preferred())
        self.ui.save_home_page.return_value = True
        with patch.object(self.store, "set_preferred", side_effect=sqlite3.OperationalError("sem espaço")):
            self.ui.edit.return_value = ""
            self.menu.set_preferred(None)
            self.ui.write.assert_called_with("Página inicial salva. Não consegui atualizar a sugestão de endereço.")
            self.presentation.notice.assert_not_called()
        self.assertTrue(self.menu.set_preferred(None))
        self.ui.save_home_page.assert_called_with("")
        self.assertEqual("", self.menu.preferred())
        self.presentation.notice.assert_called_once_with("ok", "Página inicial removida.")
        with patch.object(self.store, "preferred", side_effect=OSError("sem acesso")):
            self.assertEqual("", self.menu.preferred())
            self.ui.write.assert_called_with("sem acesso")


class WebFileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ui = Mock(dvcs=Mock())
        self.ui.dvcs.sintAmbiente.return_value = ""
        self.ui.waiting.return_value = False
        self.view = Mock()
        self.launch = Mock()
        self.inbox = ChromeDownloads(self.root)
        self.files = WebFileActions(self.ui, self.view, self.inbox, self.root / "recebidos",
                                    self.root / "leitores", start=self.launch)

    def test_download_safe_name_and_atomic_save_or_cancel(self):
        blob = b"Bytes de arquivo\x00\xff"
        upload = uuid4()
        response = "https://site.test/anexo"

        def event(method, **params):
            return {"message": json.dumps({"message": {"method": method, "params": params}})}

        def collect(events):
            return self.inbox.collect(decode_download_log(json.dumps({"value": events})))

        self.assertEqual("audio/mpeg", media_type(" Audio/MPEG; charset=UTF-8"))
        self.assertTrue(file_name("C:/tmp/COM1.txt", "text/plain").startswith("arquivo."))
        self.assertEqual("teste_.txt", file_name("../../teste?.txt", "text/plain"))
        self.assertEqual("safe.txt", file_name("../../safe.txt", "text/plain"))
        traffic = [event("Network.requestWillBeSent", url=response),
                   event("Network.responseReceivedExtraInfo", headers={"X-Example": "metadados"})]
        with patch("transporte.json.loads", wraps=json.loads) as parse:
            self.assertFalse(collect(traffic))
            parse.assert_called_once()
        self.assertTrue(collect([
            event("Network.responseReceived", response={"url": response, "mimeType": "text/plain"}),
            event("Page.downloadWillBegin", url=response, guid=str(upload), suggestedFilename="../relatório.txt"),
            event("Page.downloadProgress", guid=str(upload), state="inProgress"),
            event("Page.downloadProgress", guid=str(upload), state="completed"),
        ]))
        source = self.root / str(upload)
        source.write_bytes(blob)
        target = self.root / "recebidos" / "relatório.txt"
        self.ui.choose.return_value = 0
        self.ui.edit.return_value = str(target)
        self.files.poll()
        self.assertEqual(blob, target.read_bytes())
        self.assertFalse(source.exists())
        source.write_bytes(b"outros bytes")
        self.ui.confirm.return_value = False
        self.files.offer(WebFile("outro.txt", "text/plain", source))
        self.assertEqual(blob, target.read_bytes())
        self.ui.confirm.return_value = True
        self.files.offer(WebFile("outro.txt", "text/plain", source))
        self.assertEqual(b"outros bytes", target.read_bytes())
        self.ui.edit.return_value = ""
        self.files.offer(WebFile("cancelado.txt", "text/plain", source))
        self.ui.choose.return_value = None
        self.files.offer(WebFile("cancelado.txt", "text/plain", source, True))
        self.assertFalse(source.exists())
        self.assertFalse(collect([event("Page.downloadProgress", guid=str(upload), state="completed")]))
        collect([event("Page.downloadWillBegin", url=response, guid=str(upload), suggestedFilename="data.bin"),
                 event("Page.downloadProgress", guid=str(upload), state="canceled")])
        self.files.poll()
        self.view.notice.assert_called_with("ftp_interrupted", "Recepção de data.bin interrompida.")

    def test_webview_download_events_use_the_browser_file_and_keep_the_suggested_name(self):
        inbox = WebViewDownloads(self.root)
        guid = str(uuid4())
        first = {"id": guid, "name": "../relatório.txt", "mime": " Text/Plain; charset=UTF-8"}
        self.assertTrue(inbox.collect([dict(first, state="started")]))
        self.assertTrue(inbox.ready.empty())
        inbox.collect([dict(first, state="progress", received=150, total=None),
                       dict(first, state="progress", id="outro", received=1, total=2)])
        self.assertEqual("150 bytes", inbox.current.report())
        self.assertFalse(inbox.collect([dict(first, state="completed"),
                                        dict(first, state="interrupted", name=None, mime=None)]))
        self.assertEqual(WebFile("relatório.txt", "text/plain", self.root / guid, True), inbox.ready.get_nowait())
        self.assertEqual(WebFile("arquivo.bin", "application/octet-stream", None), inbox.ready.get_nowait())
        with self.assertRaisesRegex(BrowserError, "identificador de arquivo inválido"):
            inbox.collect([dict(first, state="completed", id="../exterior")])
        self.assertTrue(inbox.ready.empty())

    def test_inline_reader_gets_original_cached_bytes_and_can_fail(self):
        self.ui.dvcs.sintAmbiente.side_effect = lambda _, mime: '"C:/Ler áudio.exe"' if mime == "audio/x-wav" else ""
        self.ui.choose.return_value = 0
        browser = Mock()
        browser.original_source.return_value = b"Arquivo wav"
        self.ui.waiting.return_value = True
        session = Mock(browser=browser)
        self.assertFalse(self.files.offer_page({"mime": "text/html"}, session))
        self.assertFalse(self.files.offer_page({"mime": "text/plain"}, session))
        self.assertTrue(self.files.offer_page({"mime": "audio/wav", "url": "https://site.test/a.wav"}, session))
        session.worker.submit.assert_not_called()
        self.ui.waiting.return_value = False

        def run(function, *args):
            future = Future()
            try:
                future.set_result(function(*args))
            except BrowserError as error:
                future.set_exception(error)
            return future

        session.worker.submit.side_effect = run
        self.files.offer_page({"mime": "audio/wav", "url": "https://site.test/a.wav"}, session)
        self.files.poll()
        browser.original_source.assert_called_once_with(expected_url="https://site.test/a.wav")
        command, launched = self.launch.call_args.args[0]
        self.assertEqual("C:/Ler áudio.exe", command)
        self.assertEqual(b"Arquivo wav", Path(launched).read_bytes())
        local = self.root / "lido.wav"
        local.write_bytes(b"Local")
        self.launch.side_effect = OSError("Não iniciou")
        self.files.offer_page({"mime": "audio/wav", "url": local.as_uri()}, session)
        self.view.notice.assert_called_with("reader_error", "Não foi possível executar o leitor.")
        self.ui.write.assert_called_with(f"Arquivo em {local}.")
        self.assertTrue(local.is_file())
        browser.original_source.side_effect = BrowserError("sem corpo")
        self.files.offer_page({"mime": "audio/wav", "url": "https://site.test/outro.wav"}, session)
        self.files.poll()
        self.view.notice.assert_called_with("source_unavailable", "Arquivo indisponível. sem corpo")
        with patch.object(self.files, "open_reader", side_effect=OSError("sem espaço")):
            self.files.offer(WebFile("lido.wav", "audio/wav", local))
        self.assertEqual("write_error", self.view.notice.call_args.args[0])
        self.files.poll()

class ExportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.ui, self.browser, self.presentation, self.clipboard = Mock(), Mock(), Mock(), Mock()
        self.exports = PageExports(self.browser, self.ui, self.presentation, self.clipboard)
        self.page = page(item("title", "Página"), item("link", "Fonte", href="https://example.test/fonte"),
                         item("text", "Leitura"), item("end", "Fim"))

    def test_editor_keeps_draft_even_when_windows_cannot_launch_the_program(self):
        self.exports.drafts = self.directory / "rascunhos"
        self.exports.edit(None)
        self.ui.choose.return_value = None
        self.exports.edit(self.page)
        self.assertFalse(self.exports.drafts.exists())
        self.presentation.notice.assert_called_with("cancel", "Abertura do editor cancelada.")
        self.ui.choose.side_effect = [("include", 1), 1, 0]
        self.ui.dvcs.sintAmbiente.side_effect = ["", "", "editor.exe"]
        with patch("exportacao.subprocess.Popen", side_effect=[None, OSError("editor ausente")]) as launch:
            self.exports.edit(self.page)
            first = Path(launch.call_args.args[0][1])
            self.assertEqual("notepad.exe", launch.call_args.args[0][0])
            self.assertIn("Fonte [1]", first.read_text(encoding="utf-8-sig"))
            self.exports.edit(self.page)
            second = Path(launch.call_args.args[0][1])
            self.assertEqual("editor.exe", launch.call_args.args[0][0])
            self.assertNotIn("Referências", second.read_text(encoding="utf-8-sig"))
            self.presentation.notice.assert_called_with("editor_error", "Não foi possível abrir o editor configurado.")
        self.exports.drafts = first
        self.exports.edit(self.page)
        self.presentation.notice.assert_called_with("text_write_error", "Não foi possível gravar o texto para edição.")

    def test_copy_text_and_report_errors(self):
        self.exports.copy(None)
        self.clipboard.assert_not_called()
        self.exports.copy(self.page)
        self.clipboard.assert_called_once_with("Página\r\nFonte\r\nLeitura\r\n")
        self.presentation.notice.assert_called_with("copied", "Texto da página copiado.")
        self.clipboard.side_effect = OSError("Área de transferência ocupada")
        self.exports.copy(self.page)
        self.presentation.notice.assert_called_with("clipboard_error", "Não foi possível copiar a página.")
        self.ui.write.assert_called_with("Área de transferência ocupada")

    def test_windows_clipboard_transfers_ownership_only_on_success(self):
        with (patch("exportacao._user") as user, patch("exportacao._kernel") as kernel,
              patch("exportacao.memmove") as move_data):
            user.CreateWindowExW.return_value = 90
            kernel.GlobalAlloc.return_value = 27
            kernel.GlobalLock.return_value = 42
            data = "Página\0".encode("utf-16-le")
            copy_to_clipboard("Página")
            kernel.GlobalAlloc.assert_called_once_with(2, len(data))
            move_data.assert_called_once_with(42, data, len(data))
            kernel.GlobalUnlock.assert_called_once_with(27)
            user.OpenClipboard.assert_called_once_with(90)
            user.SetClipboardData.assert_called_once_with(13, 27)
            user.CloseClipboard.assert_called_once_with()
            user.DestroyWindow.assert_called_once_with(90)
            kernel.GlobalFree.assert_not_called()

            for function, closes, frees in ((user.CreateWindowExW, False, False),
                                             (kernel.GlobalAlloc, False, False),
                                             (kernel.GlobalLock, False, True),
                                             (user.OpenClipboard, False, True),
                                             (user.EmptyClipboard, True, True),
                                             (user.SetClipboardData, True, True)):
                with self.subTest(function=function):
                    user.reset_mock()
                    kernel.reset_mock()
                    original = function.return_value
                    function.return_value = 0
                    try:
                        with self.assertRaises(OSError):
                            copy_to_clipboard("Página")
                    finally:
                        function.return_value = original
                    self.assertEqual(closes, user.CloseClipboard.called)
                    self.assertEqual(frees, kernel.GlobalFree.called)
                    self.assertEqual(function is not user.CreateWindowExW, user.DestroyWindow.called)

    def test_link_copy_uses_the_address_without_extra_text_and_confirms_with_two_clicks(self):
        self.exports.copy_link("")
        self.clipboard.assert_not_called()
        self.ui.write.assert_called_once_with("Nenhum elo foi lido.")
        address = "https://example.test/not%C3%ADcia?x=1&y=2#parte"
        self.exports.copy_link(address)
        self.clipboard.assert_called_once_with(address)
        self.presentation.player.copy_confirmation.assert_called_once_with()
        self.ui.write.assert_called_with("Endereço do elo copiado.", speak=False)
        self.clipboard.side_effect = OSError("Área de transferência ocupada")
        self.exports.copy_link(address)
        self.presentation.notice.assert_called_with("clipboard_error", "Não foi possível copiar o endereço do elo.")
        self.presentation.player.copy_confirmation.assert_called_once_with()

    def test_save_references_and_append_to_legacy_file(self):
        path = self.directory / "leitura.txt"
        self.ui.edit.return_value = str(path.with_suffix(""))
        self.ui.confirm.return_value = True
        self.exports.save(self.page)
        self.assertEqual("Página\r\nFonte [1]\r\nLeitura\r\n\r\nReferências\r\n[1] https://example.test/fonte\r\n",
                         path.read_bytes().decode("utf-8"))
        old = "Ação anterior\r\n".encode("cp1252")
        path.write_bytes(old)
        self.ui.choose.return_value = ("append", 2)
        self.ui.confirm.return_value = False
        self.exports.save(self.page)
        self.assertEqual(old + "\r\nPágina\r\nFonte\r\nLeitura\r\n".encode("cp1252"), path.read_bytes())
        self.ui.choose.return_value = None
        self.exports.save(self.page)
        self.presentation.notice.assert_called_with("cancel", "Gravação cancelada.")
        path.write_bytes(b"Texto anterior")
        self.ui.choose.return_value = 1
        self.exports.save(self.page)
        self.assertTrue(path.read_bytes().startswith("Texto anterior\r\nPágina".encode("utf-8")))

    def test_save_original_with_confirmation_and_recover_after_io_error(self):
        path = self.directory / "salva.html"
        path.write_bytes(b"anterior")
        self.ui.edit.return_value = str(path)
        self.ui.confirm.return_value = False
        self.exports.save(self.page, original=True)
        self.browser.original_source.assert_not_called()
        self.assertEqual(b"anterior", path.read_bytes())
        self.ui.confirm.return_value = True
        self.browser.original_source.return_value = b"<html>original</html>"
        self.exports.save(self.page, original=True)
        self.assertEqual(b"<html>original</html>", path.read_bytes())
        self.browser.original_source.side_effect = BrowserError("Recurso indisponível")
        self.exports.save(self.page, original=True)
        self.presentation.notice.assert_called_with("source_unavailable", "A fonte da página não está disponível.")
        self.ui.edit.return_value = str(self.directory / "sem-pasta/leitura.txt")
        self.exports.save(self.page)
        self.presentation.notice.assert_called_with("text_disk_error", "Não foi possível gravar a página.")
        self.ui.edit.return_value = None
        self.exports.save(self.page)
        with self.assertRaises(FileExistsError):
            write_page(path, "Arquivo criado por outra instância".encode(), replace=False)
        self.assertEqual(b"<html>original</html>", path.read_bytes())
        self.assertEqual([path], list(self.directory.iterdir()))


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.ui = Mock()
        self.browser = Mock()
        self.worker = Mock()
        self.session = ReadingSession(self.browser, Mock(), self.worker)
        self.session.apply(page(item("text", "Vídeo")))
        self.media = MediaCommands(self.ui, self.session)

    def test_actions_serialize_and_ignore_the_old_page(self):
        first, queued, later = Future(), Future(), Future()
        self.worker.submit.side_effect = [first, queued, later]
        self.media.request("toggle", 0)
        self.media.request("seek", 10)
        self.media.poll()
        self.worker.submit.assert_called_once_with(self.browser.media_action, self.media.script, "doc",
                                                   "https://example.test/", "toggle", 0)
        first.set_result({"status": "playing"})
        self.media.poll()
        self.ui.write.assert_called_once_with("Reproduzindo.")
        self.worker.submit.assert_called_with(self.browser.media_action, self.media.script, "doc",
                                              "https://example.test/", "seek", 10)
        self.media.request("mute", 0)
        self.session.apply(page(item("text", "Novo"), document="novo"))
        self.media.request("volume", 10)
        queued.set_result({"status": "position", "position": 10})
        self.media.poll()
        self.ui.write.assert_called_once()
        self.worker.submit.assert_called_with(self.browser.media_action, self.media.script, "novo",
                                              "https://example.test/", "volume", 10)
        later.set_exception(BrowserError("A aba foi fechada."))
        self.media.poll()
        self.ui.write.assert_called_with("Controle de mídia: A aba foi fechada.")
        self.assertIsNone(self.media.pending)
        self.assertEqual(3, self.worker.submit.call_count)

    def test_announcements_and_loading_guard(self):
        self.session.navigation = Mock()
        self.media.request("toggle", 0)
        self.worker.submit.assert_not_called()
        self.ui.write.assert_called_with("Aguarde a abertura da página para controlar a mídia.")
        for result, text in (
            ({"status": "position", "position": 125}, "Posição 02:05."),
            ({"status": "volume", "volume": 50, "muted": False}, "Volume 50 por cento."),
            ({"status": "volume", "volume": 40, "muted": True}, "Volume 40 por cento. Som desligado."),
            ({"status": "mute", "muted": True}, "Som desligado."),
            ({"status": "mute", "muted": False}, "Som ligado."),
            (None, "O navegador não informou o estado da mídia."),
        ):
            self.media.report(result)
            self.ui.write.assert_called_with(text)


class ResourceTests(unittest.TestCase):
    def test_search_distinguishes_local_paths_and_network_addresses(self):
        self.assertEqual("http://LOCALHOST", address_or_search("LOCALHOST"))
        self.assertEqual("https://example.com", address_or_search("example.com"))
        self.assertEqual("ftp://local/f.txt", address_or_search("ftp://local/f.txt"))
        self.assertEqual("mailto:teste@example.test", address_or_search("mailto:teste@example.test"))
        self.assertEqual(["receita: bolo"], parse_qs(urlsplit(address_or_search("receita: bolo")).query)["q"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "arquivo local.html"
            path.write_text("<p>Teste</p>", encoding="utf-8")
            self.assertEqual(path.as_uri(), address_or_search(str(path)))

    def test_explicit_external_handler_and_special_link_activation(self):
        ui, presentation, ftp, launch, browser = Mock(), Mock(), Mock(), Mock(), Mock()
        mail = Mock()
        resources = ResourceActions(ui, presentation, ftp, launch, mail=mail)
        controls = ControlActions(browser, ui, presentation, resources)
        ftp_link = item("link", "FTP", href="ftp://host/acervo/")
        self.assertFalse(controls.activate(ftp_link))
        ftp.open.assert_called_once_with(ftp_link["href"])
        self.assertFalse(controls.activate(item("link", "Carta", href="mailto:teste@example.test")))
        mail.mailto.assert_called_once_with("mailto:teste@example.test")
        browser.activate_link.assert_not_called()
        self.assertTrue(controls.activate(item("link", "Web", href="https://example.test/")))
        browser.activate_link.assert_called_once()
        ui.confirm.return_value = False
        controls.open_external(item("frame", "Quadro", href="https://example.test/frame"))
        launch.assert_not_called()
        ui.confirm.return_value = True
        self.assertFalse(controls.activate(item("link", "Transmissão", href="rtsp://host/ao-vivo")))
        launch.assert_called_once_with("rtsp://host/ao-vivo")
        presentation.notice.assert_called_with("external_open", "Aplicativo externo ativado.")
        launch.side_effect = OSError()
        controls.open_external(item("link", "Web", href="https://example.test/"))
        presentation.notice.assert_called_with("external_error", "O Windows não conseguiu abrir o elo.")
        controls.open_external(item("heading", "Título"))
        ui.write.assert_called_with("Selecione um elo ou quadro para abrir fora do Webvox.")
        controls.open_external(item("link", "Arquivo", href="file:///C:/Windows/notepad.exe"))
        ui.write.assert_called_with("Selecione um elo HTTP, HTTPS, MMS ou RTSP para abrir fora do Webvox.")
        self.assertEqual(2, launch.call_count)

    def test_open_field_target_requires_confirmation_and_rejects_programs(self):
        ui, view, launch = Mock(), Mock(), Mock()
        resources = ResourceActions(ui, view, Mock(), launch)
        with tempfile.TemporaryDirectory() as folder:
            document = Path(folder) / "arquivo.txt"
            document.write_text("Exemplo", encoding="utf8")
            ui.confirm.return_value = False
            resources.open_field_target(str(document))
            ui.confirm.return_value = True
            resources.open_field_target(str(document.with_suffix(".exe")))
            launch.assert_not_called()
            resources.open_field_target(str(document))
            launch.assert_called_once_with(str(document))
        resources.open_field_target("https://example.test/")
        launch.assert_called_with("https://example.test/")

    def test_address_help_preserves_its_original_sound_events(self):
        ui, player, trace = Mock(), Mock(), Mock()
        view = Presentation(ui, player, trace)
        view.address_help()
        self.assertEqual(["address_example", "address_example_url", "address_dosvox", "address_dosvox_url"],
                         [entry.args[0] for entry in player.notice.call_args_list])
        self.assertIn("pesquisar", ui.write.call_args.args[0])


class FtpTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.destination = self.directory / "resultado.bin"
        self.ui, self.presentation = Mock(), Mock()
        self.ui.key.return_value = None
        self.ui.edit.return_value = str(self.destination)
        self.client = Mock()
        self.downloads = FtpDownloads(self.ui, self.presentation, self.client, self.directory)

    def test_request_fields_percent_encoding_and_invalid_commands(self):
        request = FtpRequest.parse("FTP://Ana:um%40dois@[::1]:2121/acervo/dois%20nomes/")
        self.assertEqual(("::1", 2121, "Ana", "um@dois", "/acervo/dois nomes/"),
                         (request.host, request.port, request.user, request.password, request.path))
        self.assertEqual("dois nomes.txt", request.filename)
        self.assertEqual("diretorio.txt", FtpRequest.parse("ftp://example.test").filename)
        self.assertEqual("a_b", FtpRequest.parse("ftp://example.test/a%3Ab").filename)
        for bad in ("http://host/file", "ftp:///arquivo", "ftp://host:fora/d", "ftp://host/x?q=1",
                    "ftp://host/%0D%0AQUIT", "ftp://host/\r\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                FtpRequest.parse(bad)

    def test_real_passive_file_directory_and_remote_error(self):
        self.downloads.client = FtpClient()
        with ftp_server() as endpoint:
            self.downloads.open(endpoint + "/teste.bin")
            self.assertEqual(FILE, self.destination.read_bytes())
            self.ui.dvcs.sintClek.assert_called_once_with()
            self.ui.write.assert_any_call("127.0.0.1/teste.bin", speak=False)
            self.assertEqual(["ftp_start", "ftp_destination", "ok"],
                             [c.args[0] for c in self.presentation.notice.call_args_list])
            self.presentation.notice.assert_called_with("ok", "Transferência concluída.")
            self.ui.confirm.return_value = True
            self.downloads.open(endpoint + "/acervo/")
            self.assertEqual(DIRECTORY, self.destination.read_bytes())
            self.presentation.notice.assert_any_call("ftp_directory", "Recebendo diretório remoto.")
            self.downloads.open(endpoint + "/inexistente.bin")
            self.assertEqual(DIRECTORY, self.destination.read_bytes())
            self.presentation.notice.assert_called_with("missing_file", "Arquivo ou diretório remoto indisponível.")
        self.assertEqual([self.destination], list(self.directory.iterdir()))

    def test_transfer_cancel_keeps_existing_file_and_removes_partial(self):
        def receive(_request, file, progress):
            file.write(b"parcial")
            progress(7)

        self.destination.write_bytes(b"anterior")
        self.client.receive.side_effect = receive
        self.ui.confirm.return_value = False
        self.downloads.open("ftp://host/a")
        self.client.receive.assert_not_called()
        self.ui.confirm.return_value = True
        self.ui.key.side_effect = [None, b"\x1b"]
        self.downloads.open("ftp://host/a")
        self.assertEqual(b"anterior", self.destination.read_bytes())
        self.assertEqual([self.destination], list(self.directory.iterdir()))
        self.presentation.notice.assert_called_with("ftp_interrupted", "Recepção interrompida.")

    def test_authentication_destinations_and_errors(self):
        self.downloads.open("ftp://[bad")
        self.ui.write.assert_called_with("Endereço FTP inválido.")
        self.ui.password.return_value = ""
        self.downloads.open("ftp://ana@host/a")
        self.ui.edit.assert_not_called()
        self.ui.password.return_value = "senha"
        self.ui.edit.return_value = "  "
        self.downloads.open("ftp://ana@host/a")
        self.client.receive.assert_not_called()
        self.ui.edit.return_value = str(self.destination)
        self.client.receive.side_effect = TransferFailed(Exception("530 senha ausente"))
        self.downloads.open("ftp://ana@host/a")
        self.assertEqual("senha", self.client.receive.call_args.args[0].password)
        self.presentation.notice.assert_called_with("ftp_reply", "Mensagem do servidor.")
        self.ui.write.assert_called_with("Código FTP 530.")
        self.assertFalse(self.destination.exists())
        self.client.receive.side_effect = TransferFailed(TimeoutError("Expirou"))
        self.downloads.open("ftp://host/a")
        self.ui.write.assert_called_with("A conexão FTP foi interrompida.")
        self.ui.edit.return_value = str(self.directory / "ausente" / "resultado")
        self.downloads.open("ftp://host/a")
        self.presentation.notice.assert_called_with("write_error", "Não foi possível gravar a transferência.")

    def test_transfer_clicks_toggle_locally_without_announcing_instructions(self):
        self.ui.audio.loading_click = False
        self.ui.key.side_effect = [None, b" ", b" ", None, b" ", None]
        progress = TransferProgress(self.ui)
        with patch("transferencias.monotonic", side_effect=[0, 1, 2, 3, 4, 5]):
            for _ in range(5):
                progress(1024)
            TransferProgress(self.ui)(1024)
        self.assertEqual(2, self.ui.dvcs.sintClek.call_count)
        self.ui.write.assert_not_called()

    def test_progress_keeps_user_informed_and_client_separates_disk_errors(self):
        progress = TransferProgress(self.ui)
        self.ui.key.side_effect = [None, b" ", b"p", b"\xde", b" ", b"\x1b"]
        with patch("transferencias.monotonic", side_effect=[0, 0.2, 0.3, 0.4, 0.5]):
            for size in [11, 10, 5, 4, 3]:
                progress(size)
            with self.assertRaises(TransferCancelled):
                progress(0)
        self.assertEqual(33, progress.total)
        self.ui.write.assert_called_once_with("21 bytes recebidos.")
        self.ui.dvcs.sintClek.assert_called_once_with()
        self.ui.dvcs.sintBip.assert_not_called()
        failed = Mock()
        failed.write.side_effect = OSError("disco cheio")
        with ftp_server() as endpoint, self.assertRaises(TransferWriteError):
            FtpClient.receive(FtpRequest.parse(endpoint + "/teste.bin"), failed, Mock())
        with patch("transferencias.ftplib.FTP") as factory:
            factory.return_value.connect.side_effect = TimeoutError
            with self.assertRaises(TransferFailed):
                FtpClient.receive(FtpRequest.parse("ftp://host"), BytesIO(), Mock())


class MailTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.ui, self.browser, self.presentation, self.transport = Mock(), Mock(), Mock(), Mock()
        self.configuration = {"SERVIDORSMTP": "smtp.example.test", "ENDERUSUARIO": "voz@example.test",
                              "NOMEUSUARIO": "Voz Webvox"}
        self.ui.dvcs.sintAmbiente.side_effect = lambda section, key: self.configuration.get(key, "")
        self.exclusions = self.directory / "webitens.ini"
        self.actions = MailActions(self.browser, self.ui, self.presentation, self.transport, self.directory,
                                   exclusions=self.exclusions)
        self.public_page = page(item("title", "Página"), item("text", "Conteúdo lido."),
                                url="https://example.test/folha.html")
        self.public_page["mime"] = "text/html"

    def test_exclusion_file_uses_the_same_ini_directory_as_the_legacy(self):
        roaming = self.directory / "Dosvox"
        windows = self.directory / "Windows"
        roaming.mkdir()
        windows.mkdir()
        self.assertEqual(roaming / "webitens.ini", mail_exclusions_file(roaming, windows))
        (windows / "Dosvox.ini").touch()
        self.assertEqual(windows / "webitens.ini", mail_exclusions_file(roaming, windows))
        (roaming / "Dosvox.ini").touch()
        self.assertEqual(roaming / "webitens.ini", mail_exclusions_file(roaming, windows))

    def test_settings_validation_and_encrypted_sessions(self):
        self.assertEqual("destino@example.test", mailbox("Destinatário <destino@example.test>").addr_spec)
        with self.assertRaises(ValueError):
            mailbox("a@test\nBcc: b@test")
        for values in ({"SERVIDORSMTP": ""}, {"PORTASMTP": "70000"}, {"SMTPCOMSENHA": "SIM"}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                MailSettings.read(lambda k: (self.configuration | values).get(k, ""))
        for cfg, expected, port in (({"SMTPCOMTLS": "SIM"}, "STARTTLS", 587),
                                    ({"USASSL": "SIM"}, "TLS", 465)):
            with self.subTest(encryption=expected), patch("correio.smtplib.SMTP") as starttls, patch(
                    "correio.smtplib.SMTP_SSL") as implicit_tls, patch("correio.ssl.create_default_context") as context:
                settings = MailSettings.read(lambda k: (self.configuration | cfg | {"SMTPCOMSENHA": "SIM"}).get(k, ""))
                self.assertEqual((expected, port, "voz@example.test"), (settings.encryption, settings.port, settings.username))
                factory = starttls if expected == "STARTTLS" else implicit_tls
                client = factory.return_value
                client.quit.side_effect = OSError("QUIT")
                message = Mock()
                SmtpTransport.send(settings, message, "senha-de-teste")
                client.login.assert_called_once_with(settings.username, "senha-de-teste")
                client.send_message.assert_called_once_with(message)
                client.close.assert_called_once()
                if expected == "STARTTLS":
                    self.assertEqual([call.starttls(context=context.return_value), call.ehlo()], client.mock_calls[:2])
                else:
                    self.assertIs(factory.call_args.kwargs["context"], context.return_value)
                    client.starttls.assert_not_called()

    def test_loopback_smtp_receives_exact_source_and_confirmation_gates_send(self):
        self.ui.choose.side_effect = [("original", 0), ("edit", 1)] * 2
        self.browser.original_source.return_value = b"<html>Original\x00\xff</html>"
        self.ui.edit.side_effect = ["destino@example.test", "Recomendação"]
        self.ui.confirm.side_effect = [True, False, True]
        with smtp_server() as (port, deliveries):
            self.configuration.update({"SERVIDORSMTP": "127.0.0.1", "PORTASMTP": str(port)})
            self.actions.transport = SmtpTransport()
            self.actions.share(self.public_page)
            sender, recipient, content = deliveries.get(timeout=2)
            self.assertEqual((b"<voz@example.test>", b"<destino@example.test>"), (sender, recipient))
            message = BytesParser(policy=policy.default).parsebytes(content)
            self.assertEqual("Recomendação", message["Subject"])
            attachment, = message.iter_attachments()
            self.assertEqual("folha.html", attachment.get_filename())
            self.assertEqual(self.browser.original_source.return_value, attachment.get_payload(decode=True))
            self.browser.original_source.assert_called_once_with(expected_url=self.public_page["url"])
            self.presentation.player.notice.assert_any_call("mail_new_subject")
            self.assertNotIn(call("mail_default_conversion"), self.presentation.player.notice.call_args_list)
            self.ui.edit.assert_called_with("Digite o novo assunto da carta.")
            self.presentation.notice.assert_called_with("mail_sent", "Envio concluído.")
            self.ui.edit.side_effect = ["destino@example.test", "Cancelada"]
            self.ui.confirm.side_effect = [True, False, False]
            self.actions.share(self.public_page)
            self.assertTrue(deliveries.empty())
            self.presentation.notice.assert_called_with("mail_cancel", "Envio cancelado.")

    def test_local_mail_composition_editing_and_password_prompt(self):
        self.configuration.update({"SMTPCOMTLS": "SIM", "SMTPCOMSENHA": "SIM", "CONTAUSUARIO": "usuario",
                                   "EDITOR": "editor.exe", "SCCV": "base64 inválido"})
        self.ui.edit.return_value = "Assunto"
        self.ui.password.return_value = "senha-do-teclado"
        self.ui.confirm.side_effect = [True, True, True]

        def save(args):
            Path(args[1]).write_text("Mensagem revisada.", encoding="utf-8")

        with patch("correio.subprocess.Popen", side_effect=save) as editor:
            self.actions.mailto("mailto:destino@example.test?subject=S1%0AS2&body=Rascunho")
        editor.assert_called_once()
        self.ui.edit.assert_called_once_with("Qual o assunto da carta?", "S1 S2")
        self.presentation.player.notice.assert_any_call("mail_ask_subject")
        settings, message, password = self.transport.send.call_args.args
        self.assertEqual(("usuario", "senha-do-teclado"), (settings.username, password))
        self.assertEqual("Mensagem revisada.\n", message.get_content())

    def test_cancel_configuration_missing_content_and_write_errors(self):
        self.actions.share(None)
        self.ui.choose.return_value = None
        self.actions.share(self.public_page)
        self.ui.choose.return_value = 1
        self.ui.edit.return_value = ""
        self.actions.share(self.public_page)
        self.presentation.notice.assert_called_with("mail_cancel", "Envio cancelado.")
        self.ui.choose.return_value = 0
        self.ui.edit.return_value = "destino@example.test"
        self.browser.original_source.side_effect = BrowserError("Sem fonte")
        self.actions.share(self.public_page)
        self.presentation.notice.assert_called_with("source_unavailable", "A fonte da página não está disponível.")
        self.actions.mailto("mailto://[mau")
        self.ui.write.assert_called_with("Endereço de e-mail inválido.")
        self.actions.mailto("mailto:endereco-incompleto")
        self.ui.write.assert_called_with("Confira o endereço do destinatário e as configurações SMTP do Cartavox.")
        self.ui.edit.return_value = None
        self.actions.mailto("mailto:destino@example.test")
        self.ui.edit.return_value = "Assunto"
        self.ui.confirm.side_effect = [True]
        with patch("correio.subprocess.Popen", side_effect=OSError("editor")):
            self.actions.mailto("mailto:destino@example.test")
        self.presentation.notice.assert_called_with("editor_error", "Não foi possível editar a mensagem.")
        self.ui.confirm.side_effect = [True, False]
        self.configuration["EDITOR"] = ""
        with patch("correio.subprocess.Popen") as launch:
            self.actions.mailto("mailto:destino@example.test")
            self.assertEqual("notepad.exe", launch.call_args.args[0][0])
        self.transport.send.assert_not_called()

    def test_text_share_uses_legacy_password_and_reports_transport_failure(self):
        self.configuration.update({"SMTPCOMTLS": "SIM", "SMTPCOMSENHA": "SIM", "SCCV": "c2VuaGE="})
        self.ui.choose.side_effect = [("text", 1), ("edit", 1), ("default", 0)] * 2
        self.ui.edit.side_effect = ["destino@example.test", "", "destino@example.test", ""]
        self.ui.confirm.side_effect = [True, False, True] * 2
        self.transport.send.side_effect = smtplib.SMTPException("erro")
        self.actions.share(self.public_page)
        _, message, password = self.transport.send.call_args.args
        self.assertEqual("senha", password)
        self.assertIn("Conteúdo lido.", message.get_content())
        self.presentation.notice.assert_called_with("mail_error", "Erro de comunicação ao enviar a carta.")
        self.configuration["SCCV"] = ""
        self.ui.password.return_value = ""
        self.actions.share(self.public_page)
        self.transport.send.assert_called_once()
        self.presentation.notice.assert_called_with("mail_cancel", "Envio cancelado.")

    def test_share_keeps_the_suggested_subject_or_cancels_before_sending(self):
        self.ui.choose.side_effect = [("text", 1), ("keep", 0), ("default", 0), ("text", 1), None]
        self.ui.edit.return_value = "destino@example.test"
        self.ui.confirm.side_effect = [True, False, True]
        self.actions.share(self.public_page)
        message = self.transport.send.call_args.args[1]
        self.assertEqual(f"Webvox recomenda: {self.public_page['url']}", message["Subject"])
        self.ui.edit.assert_called_once()
        self.actions.share(self.public_page)
        self.transport.send.assert_called_once()
        self.presentation.notice.assert_called_with("mail_cancel", "Envio cancelado.")

    def test_text_conversion_filters_only_matching_legacy_lines(self):
        self.public_page["items"] += (item("text", "Início do Conteúdo lido."), item("text", "Informação útil."))
        self.ui.edit.return_value = "destino@example.test"
        cases = [
            (("custom", 0), "  CONTEÚDO\tLIDO.\r\n", "cp1252", False, False),
            (1, "  CONTEUDO LIDO.\n", "utf-8-sig", False, False),
            (("default", 0), "Conteúdo lido.", "cp1252", True, False),
            (None, "Conteúdo lido.", "cp1252", True, False),
            (("custom", 1), None, None, True, True),
        ]
        for choice, exclusions, encoding, preserved, missing in cases:
            with self.subTest(choice=choice, encoding=encoding):
                if exclusions is not None:
                    self.exclusions.write_bytes(exclusions.encode(encoding))
                else:
                    self.exclusions.unlink(missing_ok=True)
                self.ui.choose.side_effect = [("text", 1), ("keep", 0), choice]
                self.ui.confirm.side_effect = [True, False, True]
                self.actions.share(self.public_page)
                body = self.transport.send.call_args.args[1].get_content()
                self.assertEqual(preserved, "Conteúdo lido." in body.splitlines())
                self.assertIn("Início do Conteúdo lido.\nInformação útil.\n", body)
                self.assertEqual(missing, call("mail_keep_default", "Lista de exclusão indisponível. Vou manter a conversão padrão.")
                                 in self.presentation.notice.call_args_list)

    def test_cancel_sender_or_send_plain_text_without_html_conversion(self):
        self.public_page["mime"] = "text/plain"
        self.ui.edit.return_value = "destino@example.test"
        self.ui.choose.side_effect = [("text", 1), ("keep", 0)]
        self.ui.confirm.side_effect = [False]
        self.actions.share(self.public_page)
        self.transport.send.assert_not_called()
        self.presentation.notice.assert_called_with("mail_cancel", "Envio cancelado.")
        self.ui.choose.side_effect = [("text", 1), ("keep", 0)]
        self.ui.confirm.side_effect = [True, False, True]
        self.actions.share(self.public_page)
        self.transport.send.assert_called_once()
        self.assertNotIn(call("mail_default_conversion"), self.presentation.player.notice.call_args_list)

    def test_distinguishes_a_draft_failure_from_a_refused_smtp_greeting(self):
        self.ui.edit.return_value = "Assunto"
        self.ui.confirm.return_value = True
        blocked = self.directory / "arquivo"
        blocked.write_bytes(b"reservado")
        self.actions.drafts = blocked
        self.actions.mailto("mailto:destino@example.test")
        self.presentation.notice.assert_called_with("mail_draft_error", "Erro no disco. A carta não foi enviada.")
        self.transport.send.assert_not_called()

        self.ui.confirm.side_effect = [False, True]
        with smtp_server(b"421 Servico temporariamente indisponivel") as (port, deliveries):
            self.configuration.update({"SERVIDORSMTP": "127.0.0.1", "PORTASMTP": str(port)})
            self.actions.transport = SmtpTransport()
            self.actions.mailto("mailto:destino@example.test")
            self.presentation.notice.assert_called_with("mail_server_rejected", "O servidor não aceitou a conexão.")
            self.ui.write.assert_called_with("Código SMTP 421.")
            self.assertTrue(deliveries.empty())


class BatchTests(unittest.TestCase):
    def test_batch_configuration_menu_and_original_or_text_exports(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "Buscador.ini"
            target = root / "saida"
            source.write_text('; comentário\n\n[TERÇA]"http://localhost/?a=b"=Teste terça\n'
                              '[QUARTA]https://localhost/amanha=Outro\nsem separador\n'
                              'https://localhost/geral=Geral.htm\n', encoding="cp1252")
            self.assertEqual([("http://localhost/?a=b", "Teste terça"), ("https://localhost/geral", "Geral.htm")],
                             list(scheduled_pages(source, 1)))
            ui, view, browser, worker = Mock(), Mock(), Mock(), Mock()
            batch = BatchPages(ui, view, worker, lambda: nullcontext(browser), source, target)
            ui.choose.return_value = None
            batch()
            worker.submit.assert_not_called()
            browser.snapshot.return_value = page(item("text", "Original"))
            browser.original_source.return_value = b"<p>Original</p>"
            batch.receive([("https://localhost", "Original.htm"), ("https://localhost", "../sem")], True, False)
            self.assertEqual(b"<p>Original</p>", (target / "Original.htm").read_bytes())
            browser.snapshot.return_value = page(item("link", "Local", href="https://localhost/"))
            task = Future()
            worker.submit.return_value = task
            ui.choose.return_value = ("text", 1)
            ui.confirm.return_value = True
            batch()
            batch.poll()
            batch()
            ui.write.assert_any_call("O Buscador já está recebendo páginas.")
            task.set_result(batch.receive([("https://localhost", "Texto"), ("invalid", "../fora")], False, True))
            batch.poll()
            self.assertIn("[1] https://localhost/", (target / "Texto.txt").read_text(encoding="utf-8-sig"))
            ui.write.assert_any_call("Páginas que não foram gravadas. ../fora.")
            batch.source = root / "ausente.ini"
            batch()
            view.notice.assert_called_with("batch_missing", "Não consegui ler o arquivo de endereços do Buscador.")
            source.write_text("; apenas comentário", encoding="cp1252")
            batch.source = source
            batch()
            ui.write.assert_called_with("O Buscador não tem páginas previstas para hoje.")
            batch.request = Future()
            batch.request.set_exception(BrowserError("Chrome fechado"))
            batch.poll()
            ui.write.assert_called_with("O Buscador não conseguiu gravar as páginas. Chrome fechado")

    def test_batch_distinguishes_written_files_from_http_error_pages(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            browser, ui, view = Mock(), Mock(), Mock()
            batch = BatchPages(ui, view, Mock(), lambda: nullcontext(browser), root / "Buscador.ini", root)
            browser.original_source.return_value = b"<p>Documento original</p>"
            browser.snapshot.return_value = {**page(item("title", "Erro")), "status": 404}
            for original in (True, False):
                with self.subTest(original=original):
                    batch.request = Future()
                    batch.request.set_result(batch.receive([("https://example.test/", "Ausente")], original, False))
                    batch.poll()
                    view.notice.assert_called_with("batch_nothing_saved", "O Buscador não gravou páginas.",
                                                   interruptible=True)
            self.assertEqual([], list(root.iterdir()))
            browser.original_source.assert_not_called()
            browser.snapshot.return_value = {**page(item("title", "Documento")), "status": 200}
            batch.request = Future()
            batch.request.set_result(batch.receive([("https://example.test/", "Documento")], True, False))
            batch.poll()
            self.assertEqual(b"<p>Documento original</p>", (root / "Documento.htm").read_bytes())
            view.notice.assert_any_call("batch_first_saved", "Primeira página gravada.", interruptible=True)
            view.notice.assert_called_with("batch_complete", "O Buscador concluiu a gravação.", interruptible=True)


class StartupAndRecoveryTests(unittest.TestCase):
    def test_window_rechecks_dvcs_buffer_before_waiting_or_moving_continuously(self):
        for continuous in (False, True):
            with self.subTest(continuous=continuous):
                ui, commands, presentation, session = Mock(dvcs=KEYS), Mock(), Mock(), Mock()
                ui.key.side_effect = [None, b"q"]
                ui.waiting.return_value = True
                ui.speaking.return_value = False
                commands.dispatch.return_value = "quit"
                session.cursor.page = None
                session.cursor.current = item("text", "Item atual")
                window = ReadingWindow(ui, commands, presentation, session)
                window.continuous = continuous
                window.run(None)
                commands.move.assert_not_called()
                ui.wait_input.assert_not_called()

    def test_chrome_authentication_uses_only_the_advertised_loopback_debugger(self):
        with self.assertRaisesRegex(BrowserError, "autenticação HTTP"):
            ChromeAuthentication.connect("example.test:9222")
        with patch("autenticacao_chrome.build_opener") as opener:
            opener.return_value.open.return_value = BytesIO(
                b'{"webSocketDebuggerUrl":"ws://127.0.0.1:9333/devtools/browser/a"}'
            )
            with self.assertRaisesRegex(BrowserError, "autenticação HTTP"):
                ChromeAuthentication.connect("localhost:9222")

    def test_chrome_authentication_fails_when_the_local_channel_closes_during_start(self):
        socket = Mock()
        socket.recv.return_value = ""
        with patch.object(ChromeAuthentication, "connect", return_value=socket):
            with self.assertRaisesRegex(BrowserError, "não preparou"):
                ChromeAuthentication("127.0.0.1:9222", "aba")
        socket.shutdown.assert_called_once()

    def test_driver_missing_and_shim_resolution(self):
        with patch("transporte.shutil.which", return_value=None):
            with self.assertRaisesRegex(BrowserError, "ausente"):
                driver_binary(None)
        with tempfile.TemporaryDirectory() as directory:
            shim = Path(directory) / "driver.exe"
            actual = Path(directory) / "original" / "chromedriver.exe"
            shim.with_suffix(".shim").write_text(f'path = "{actual}"\n', encoding="utf-8")
            self.assertEqual(actual, driver_binary(shim))
            shim.with_suffix(".shim").write_text("instrução desconhecida", encoding="utf-8")
            self.assertEqual(shim, driver_binary(shim))

    def test_local_transport_startup_and_network_failures(self):
        with patch("transporte.subprocess.Popen") as start, patch("transporte.queue.Queue") as ports:
            process = start.return_value
            process.stdout.__enter__.return_value = iter([])
            ports.return_value.get.side_effect = queue.Empty
            with self.assertRaisesRegex(BrowserError, "porta local"):
                WebDriverProcess("driver.exe")
        with patch("transporte.subprocess.Popen") as start:
            process = start.return_value
            process.stdout.__enter__.return_value = iter(["ChromeDriver started successfully on port 54001."])
            transport = WebDriverProcess("driver.exe")
            self.assertEqual("http://127.0.0.1:54001", transport.endpoint)
            transport.http = Mock()
            transport.http.open.side_effect = URLError("conexão fechada")
            with self.assertRaisesRegex(BrowserError, "conexão fechada"):
                transport.request("GET", "/status")
            transport.close()

    def test_download_transport_decodes_and_reuses_an_isolated_interpreter(self):
        with patch("transporte.subprocess.Popen") as start:
            process = start.return_value
            process.stdout.__enter__.return_value = iter(["ChromeDriver started successfully on port 54001."])
            transport = WebDriverProcess("driver.exe")
        try:
            event = {"message": {"method": "Network.responseReceived", "params": {"response": {
                "url": "https://example.test/anexo", "mimeType": "application/octet-stream",
                "headers": {"Content-Type": "application/x-webvox"},
            }}}}
            transport.http = Mock()
            transport.http.open.side_effect = [BytesIO(json.dumps({"value": [{"message": json.dumps(event)}]}).encode()),
                                               BytesIO(b"invalido")]
            options = {"decode_downloads": True}
            self.assertEqual((("Network.responseReceived", "https://example.test/anexo", "application/x-webvox"),),
                             transport.request("POST", "/log", **options))
            interpreter = transport.download_decoder
            with self.assertRaisesRegex(BrowserError, "eventos de transferência inválidos"):
                transport.request("POST", "/log", **options)
            self.assertIs(interpreter, transport.download_decoder)
        finally:
            transport.close()

    def test_driver_options_close_on_failure_and_chrome_path(self):
        with patch("driver.WebDriverProcess") as start_driver:
            process = start_driver.return_value
            process.request.side_effect = BrowserError("não iniciou")
            with self.assertRaisesRegex(BrowserError, "não iniciou"):
                Browser(visible=True, chrome="chrome.exe")
            process.close.assert_called_once()
            process.request.side_effect = None
            process.request.return_value = {"sessionId": "id", "capabilities": {}}
            process.request.reset_mock()
            with Browser(visible=True, minimized=True, chrome="chrome.exe") as browser:
                options = process.request.call_args_list[0].args[2]["capabilities"]["alwaysMatch"]["goog:chromeOptions"]
                self.assertIn("--start-minimized", options["args"])
                self.assertNotIn("--headless", options["args"])
                with self.assertRaisesRegex(BrowserError, "HTTP"):
                    browser.navigate("about:blank")
                browser.alert()
                browser.answer_alert(True)
                browser.answer_alert(False)
                with self.assertRaisesRegex(BrowserError, "caminho absoluto"):
                    browser.edit(item("edit", "arquivo", inputType="file", node=0), "relativo.txt")

    def test_driver_uses_main_document_after_waiting_for_slow_resources(self):
        with patch("driver.WebDriverProcess") as start_driver:
            start_driver.return_value.request.return_value = {"sessionId": "id", "capabilities": {}}
            with Browser() as browser, patch.object(browser, "command", side_effect=BrowserError("lento", "timeout")):
                with patch.object(browser, "execute", return_value=True):
                    browser.navigate("https://example.test/")
                with patch.object(browser, "execute", side_effect=BrowserError("sem documento")):
                    with self.assertRaisesRegex(BrowserError, "lento"):
                        browser.navigate("https://example.test/")

    def test_chrome_preparation_and_webdriver_use_the_same_profile_directory(self):
        profile = Path("dados de teste/perfil-chrome")
        chrome = "chrome.exe"
        with patch("driver.subprocess.run") as launch:
            prepare_chrome_profile(chrome, profile, "https://example.test/")
        args = launch.call_args.args[0]
        self.assertEqual(os.path.abspath(chrome), args[0])
        self.assertEqual("https://example.test/", args[-1])
        self.assertEqual({"check": True}, launch.call_args.kwargs)

        with patch("driver.WebDriverProcess") as start_driver:
            process = start_driver.return_value
            process.request.return_value = {"sessionId": "id", "capabilities": {}}
            with Browser(chrome=chrome, profile=profile):
                start = process.request.call_args_list[0].args[2]
                options = start["capabilities"]["alwaysMatch"]["goog:chromeOptions"]
        self.assertIn(args[-2], options["args"])

    def test_profile_prefers_installed_chrome_and_normal_start_uses_bundle(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            bundled = root / "navegador/chrome-win32/chrome.exe"
            installed = root / "programas/Google/Chrome/Application/chrome.exe"
            for path in (bundled, installed):
                path.parent.mkdir(parents=True)
                path.touch()
            paths = {"ProgramW6432": str(root / "ausente"), "ProgramFiles": str(root / "programas")}
            with patch.dict(os.environ, paths, clear=True):
                self.assertEqual(str(bundled), chrome_binary(root))
                self.assertEqual(str(installed), chrome_binary(root, prefer_installed=True))
                self.assertEqual("personalizado.exe", chrome_binary(root, "personalizado.exe", prefer_installed=True))

    def test_window_browser_errors_and_alert_answers(self):
        ui, commands, presentation, session = Mock(), Mock(), Mock(), Mock()
        window = ReadingWindow(ui, commands, presentation, session)
        browser = session.browser
        browser.alert.return_value = "Mensagem do site"
        session.worker = None
        ui.confirm.return_value = True
        window.attempt(Mock(side_effect=BrowserError("alerta", "unexpected alert open")))
        browser.answer_alert.assert_called_with(True)
        session.refresh.assert_called_with(observe_navigation=True)
        session.worker = Mock()
        window.next_refresh = 100
        window.attempt(Mock(side_effect=BrowserError("alerta", "unexpected alert open")))
        session.refresh.assert_called_once()
        self.assertEqual(window.next_refresh, 0)
        browser.alert.side_effect = BrowserError("diálogo fechado")
        window.attempt(Mock(side_effect=BrowserError("alerta", "unexpected alert open")))
        session.cancel_navigation.assert_called_once()
        ui.write.assert_called_with("Navegador: diálogo fechado")
        window.attempt(Mock(side_effect=BrowserError("rede indisponível")))
        ui.write.assert_called_with("Navegador: rede indisponível")
        self.assertIsNone(ui.pending_key)

    def test_window_answers_authentication_and_cancels_without_speaking_credentials(self):
        ui, commands, presentation, session = Mock(), Mock(), Mock(), Mock()
        window = ReadingWindow(ui, commands, presentation, session)
        browser = session.browser
        error = BrowserError("Autentique-se", "authentication required")
        browser.authentication.return_value = {"id": 4, "origin": "http://localhost", "rejected": False}
        ui.edit.return_value = "conta sintética"
        ui.password.return_value = "senha sintética"
        session.resume_after_dialog.return_value = True
        self.assertEqual("loading", window.attempt(Mock(side_effect=error)))
        browser.answer_authentication.assert_called_once_with(4, "conta sintética", "senha sintética")
        ui.write.assert_any_call("A conexão usa HTTP sem criptografia.")
        self.assertEqual([call("Autenticação para http://localhost"), call("A conexão usa HTTP sem criptografia.")],
                         ui.write.call_args_list)
        session.resume_after_dialog.return_value = False
        browser.authentication.return_value = {"id": 5, "origin": "https://example.test", "rejected": True}
        ui.edit.return_value = None
        ui.password.reset_mock()
        window.next_refresh = 100
        self.assertIsNone(window.attempt(Mock(side_effect=error)))
        self.assertEqual(0, window.next_refresh)
        browser.answer_authentication.assert_called_with(5)
        ui.password.assert_not_called()
        presentation.notice.assert_any_call("http_authentication_rejected", "Autenticação não foi aceita.")
        presentation.notice.assert_any_call("cancel", "Autenticação cancelada.")

    def test_frame_error_recovers_without_masking_other_errors(self):
        with patch("driver.WebDriverProcess") as start_driver:
            process = start_driver.return_value
            process.request.return_value = {"sessionId": "id", "capabilities": {}}
            browser = Browser()
            browser.frames = ("quadro",)
            top = {"top": True, "items": []}
            with patch.object(browser, "execute", side_effect=[BrowserError("Sumiu", "no such frame"), top]):
                self.assertEqual((), browser.snapshot()["frames"])
                process.request.assert_called_with("POST", "/session/id/frame", {"id": None}, timeout=25)
            with patch.object(browser, "execute", return_value=top):
                with self.assertRaisesRegex(BrowserError, "saiu da página"):
                    browser.focus_frames(("quadro",))
            with patch.object(browser, "execute", side_effect=BrowserError("Erro de script", "javascript error")):
                with self.assertRaisesRegex(BrowserError, "Erro de script"):
                    browser.snapshot()
            process.request.side_effect = BrowserError("Encerrado")
            browser.close()
            process.close.assert_called_once()

    def test_source_decode_and_frame_resolution_errors(self):
        with patch("driver.WebDriverProcess") as start_driver:
            start_driver.return_value.request.return_value = {"sessionId": "id", "capabilities": {}}
            with Browser() as browser:
                url = "https://example.test/data"
                top = {"frame": {"id": "host", "url": url}}
                tree = {"frameTree": top}
                details = [url, url, "utf-8", None, None]
                with (patch.object(browser, "execute", side_effect=[details, [url, None]]),
                      patch.object(browser, "cdp", side_effect=[tree, {"base64Encoded": True, "content": "/w=="}])):
                    self.assertEqual(b"\xff", browser.original_source())
                browser.frames = ("quadro-ausente",)
                with (patch.object(browser, "execute", return_value=details),
                      patch.object(browser, "cdp", return_value=tree)):
                    with self.assertRaisesRegex(BrowserError, "recurso original do quadro"):
                        browser.original_source()
                    with self.assertRaisesRegex(BrowserError, "documento mudou"):
                        browser.original_source(expected_url=url + "/outro")
                with patch.object(browser, "execute", return_value=[
                    "about:srcdoc", "about:srcdoc", "inexistente", "texto", None
                ]):
                    with self.assertRaisesRegex(BrowserError, "codificação original"):
                        browser.original_source()

                element = {ELEMENT_KEY: "f.A.d.B.e.3"}
                top["childFrames"] = [{"frame": {"id": "A", "loaderId": "B", "url": url}}]
                browser.responses = Mock()
                browser.responses.body.side_effect = BrowserError("O corpo saiu do coletor.")
                with (patch.object(browser, "execute", side_effect=[
                        [*details[:-1], element], [url, element]]),
                      patch.object(browser, "cdp", side_effect=[
                          tree, BrowserError("Sem recurso no quadro."),
                          {"base64Encoded": False, "body": "Fonte original"}]) as cdp):
                    self.assertEqual(b"Fonte original", browser.original_source())
                    cdp.assert_called_with("Network.getResponseBody", requestId="B")
                browser.responses.body.side_effect = None
                browser.responses.body.return_value = b"Fonte antiga"
                with patch.object(browser, "execute", side_effect=[
                        [*details[:-1], element], [url, {ELEMENT_KEY: "f.A.d.C.e.4"}]]):
                    with self.assertRaisesRegex(BrowserError, "documento mudou"):
                        browser.original_source(expected_url=url)

    def test_chrome_response_collector_uses_loader_and_accepts_empty_and_binary_bodies(self):
        with patch("respostas_chrome.create_connection") as connect:
            socket = connect.return_value
            socket.recv.side_effect = [
                '{"type":"event","method":"unused"}',
                '{"id":1,"type":"success","result":{"collector":"local"}}',
                '{"id":2,"type":"success","result":{"bytes":{"type":"base64","value":"/w=="}}}',
                '{"id":3,"type":"success","result":{"bytes":{"type":"string","value":"ação"}}}',
                '{"id":4,"type":"success","result":{"bytes":{"type":"string","value":""}}}',
                '{"id":5,"type":"success","result":{"bytes":{"type":"base64","value":"!"}}}',
                '{"id":6,"type":"success","result":{"bytes":{"type":"desconhecido"}}}',
                '{"id":7,"type":"error","message":"O corpo não está disponível."}',
                OSError("Conexão encerrada."),
            ]
            responses = ChromeResponses("ws://localhost:55555/session/abc")
            self.assertEqual(b"\xff", responses.body("EXTERNO"))
            sent = json.loads(socket.send.call_args.args[0])
            self.assertEqual({"collector": "local", "request": "EXTERNO", "dataType": "response"}, sent["params"])
            self.assertEqual("ação".encode(), responses.body("INTERNO"))
            self.assertEqual(b"", responses.body("VAZIO"))
            for message in ("formato inválido", "formato desconhecido", "não está disponível", "comunicação BiDi"):
                with self.subTest(message=message), self.assertRaisesRegex(BrowserError, message):
                    responses.body("OUTRO")
            responses.close()
            socket.close.assert_called_once_with(timeout=0)

    def test_chrome_response_collector_rejects_nonlocal_connections_and_closes_after_failure(self):
        for endpoint in ("ws://example.test/session/1", "http://localhost:55555/", "ws://user@localhost:55555/"):
            with self.subTest(endpoint=endpoint), self.assertRaisesRegex(BrowserError, "endereço BiDi local"):
                ChromeResponses(endpoint)
        with patch("respostas_chrome.create_connection", side_effect=OSError):
            with self.assertRaisesRegex(BrowserError, "iniciar a captura"):
                ChromeResponses("ws://localhost:55555/session/id")
        with patch("respostas_chrome.create_connection") as connect:
            socket = connect.return_value
            socket.recv.return_value = '{"id":1,"type":"error","message":"Comando indisponível"}'
            with self.assertRaisesRegex(BrowserError, "captura de respostas não está disponível"):
                ChromeResponses("ws://localhost:55555/session/id")
            socket.close.assert_called_once_with(timeout=0)

    def test_chrome_download_cancellation_targets_the_active_file(self):
        browser = Mock()
        Browser.cancel_download(browser, "id")
        browser.cdp.assert_called_once_with("Browser.cancelDownload", guid="id")

    def test_stop_loading_uses_the_local_chrome_target_and_requires_acknowledgment(self):
        with patch("respostas_chrome.create_connection") as connect:
            socket = connect.return_value
            socket.recv.side_effect = ['{"id":1,"result":{}}', '{"id":1,"error":{"code":-32000}}']
            stop_chrome_loading("localhost:50901", "tab")
            self.assertEqual("ws://127.0.0.1:50901/devtools/page/tab", connect.call_args.args[0])
            self.assertEqual("Page.stopLoading", json.loads(socket.send.call_args.args[0])["method"])
            with self.assertRaisesRegex(BrowserError, "não confirmou"):
                stop_chrome_loading("localhost:50901", "tab")
            with self.assertRaisesRegex(BrowserError, "não confirmou"):
                stop_chrome_loading("example.test:50901", "tab")
            self.assertEqual(2, connect.call_count)

    def test_menu_return_waits_for_feedback_and_never_speaks_the_program_name(self):
        ui, commands, presentation, session = Mock(dvcs=KEYS), Mock(), Mock(), Mock()
        session.navigation = None
        session.cursor.page = None
        commands.reading = False
        commands.dispatch.side_effect = [None, "quit"]
        ui.key.side_effect = [b"t", None, None, b"q"]
        ui.speaking.side_effect = [True, False]
        window = ReadingWindow(ui, commands, presentation, session)
        window.run(None)
        self.assertEqual(2, commands.menu.call_count)
        self.assertEqual(2, ui.speaking.call_count)
        ui.write_page.assert_not_called()

    def test_window_continuous_reading_can_pause(self):
        ui, commands, presentation, session = Mock(dvcs=KEYS), Mock(), Mock(), Mock()
        ui.key.side_effect = [b"\xde", None, b" ", b"q"]
        ui.deadline.return_value = 0
        ui.speaking.return_value = False
        session.cursor.page = None
        session.cursor.current = item("text", "Frase sendo ouvida")
        session.cursor.index = 1
        commands.open.return_value = "continuous"
        commands.dispatch.return_value = "quit"
        window = ReadingWindow(ui, commands, presentation, session)
        window.run("https://example.test/")
        commands.open.assert_called_once_with("https://example.test/")
        commands.move.assert_called_once_with(1, continuous=True)
        commands.dispatch.assert_called_once_with(b"q")
        ui.trace.assert_called_once_with("reading_interrupted", item="Frase sendo ouvida", text="Frase sendo ouvida", index=1)
        presentation.notice.assert_called_once_with("exit", "Acesso à Web terminado.")

    def test_window_interrupts_voice_and_executes_command_at_the_current_item(self):
        ui, commands, presentation, session = Mock(dvcs=KEYS), Mock(), Mock(), Mock()
        ui.key.side_effect = [None, KEYS.ESQUERDA, b"q"]
        ui.deadline.return_value = 0
        ui.speaking.return_value = True
        session.cursor.page = None
        session.cursor.current = item("text", "Trecho atual")
        session.cursor.index = 5
        commands.open.return_value = "continuous"
        commands.dispatch.side_effect = [True, "quit"]
        window = ReadingWindow(ui, commands, presentation, session)
        calls = Mock()
        calls.attach_mock(ui.stop_speech, "stop")
        calls.attach_mock(commands.dispatch, "dispatch")
        with patch("janela.time.sleep"):
            window.run("https://example.test/")
        commands.move.assert_not_called()
        self.assertEqual([call.stop(), call.dispatch(KEYS.ESQUERDA), call.stop(), call.dispatch(b"q")], calls.mock_calls)
        ui.trace.assert_called_once_with("reading_interrupted", item="Trecho atual", text="Trecho atual", index=5)

    def test_window_starts_reading_after_background_navigation_only(self):
        ui, commands, presentation, session = Mock(dvcs=KEYS), Mock(), Mock(), Mock()
        commands.resume.return_value = "continuous"
        commands.report_http_error.return_value = False
        session.cursor.page = page(item("text", "Antes"))
        window = ReadingWindow(ui, commands, presentation, session)
        window.refresh()
        commands.resume.assert_not_called()
        session.observe.side_effect = lambda: setattr(session.cursor, "page", page(item("title", "Novo"), document="nova"))
        window.refresh()
        self.assertTrue(window.continuous)
        ui.stop_speech.assert_called_once()
        commands.resume.assert_called_once()
        commands.report_http_error.return_value = True
        session.observe.side_effect = lambda: setattr(session.cursor, "page", page(item("title", "Erro"), document="bloqueada"))
        window.refresh()
        self.assertFalse(window.continuous)
        commands.resume.assert_called_once()

    def test_window_uses_the_current_map_during_an_arrow_burst(self):
        ui, commands, presentation, session = Mock(dvcs=KEYS), Mock(), Mock(), Mock()
        ui.key.side_effect = [KEYS.BAIXO, None, KEYS.BAIXO, None, None, b"q"]
        commands.fast_navigation.side_effect = lambda key: key == KEYS.BAIXO
        commands.dispatch.side_effect = [True, True, "quit"]
        session.navigation = None
        session.cursor.page = page(item("text", "Mapa atual"))
        session.observation_ready.return_value = False
        window = ReadingWindow(ui, commands, presentation, session)
        with patch("janela.time.monotonic", side_effect=[1.0, 1.01, 1.03, 1.06, 1.08, 1.081, 1.09]):
            window.run(None)
        self.assertEqual([call(KEYS.BAIXO), call(KEYS.BAIXO), call(b"q")], commands.dispatch.call_args_list)
        session.observe.assert_called_once_with()
        ui.trace.assert_called_once_with("snapshot_deferred")
        self.assertEqual([call(2), call(2)], ui.wait_input.call_args_list)
        self.assertIsNone(window.refresh_deadline)

    def test_window_refreshes_a_ready_map_even_when_arrows_keep_arriving(self):
        ui, commands, presentation, session = Mock(dvcs=KEYS), Mock(), Mock(), Mock()
        session.navigation = None
        session.cursor.page = page(item("text", "Mapa atual"))
        session.observation_ready.return_value = True
        window = ReadingWindow(ui, commands, presentation, session)
        window.next_refresh = 3.0
        window.refresh_after_keys = 2.04
        self.assertFalse(window.refresh_due(2.0))
        window.refresh_after_keys = 2.24
        self.assertFalse(window.refresh_due(2.19))
        self.assertTrue(window.refresh_due(2.21))
        ui.trace.assert_called_once_with("snapshot_deferred")
        session.navigation = object()
        self.assertFalse(window.refresh_due(2.22))

    def test_window_pulses_until_page_load_finishes(self):
        ui, commands, presentation = Mock(dvcs=KEYS), Mock(), Mock()
        session = ReadingSession(Mock(), Mock(), Mock())
        request = Future()
        session.worker.submit.return_value = request
        session.start_navigation(Mock(), "link")
        ui.key.side_effect = [None, None, b"q"]
        commands.dispatch.return_value = "quit"
        commands.finish_navigation.side_effect = lambda: session.cancel_navigation()
        window = ReadingWindow(ui, commands, presentation, session)
        ui.wait_input.side_effect = lambda _: None if ui.wait_input.call_count == 1 else request.set_result(None)
        with patch("janela.time.monotonic", side_effect=[1.0, 1.36, 1.9]):
            window.run(None)
        self.assertEqual(2, presentation.loading_click.call_count)
        commands.finish_navigation.assert_called_once()
        self.assertIsNone(session.navigation)

    def test_event_log_flushes_navigation_on_a_separate_thread(self):
        writer_threads = []
        encode = json.dumps

        def capture(event, **options):
            writer_threads.append(get_ident())
            return encode(event, **options)

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "registro.jsonl"
            with patch("app.json.dumps", side_effect=capture), app.event_log(path) as trace:
                trace("key", key="0050")
                trace("reading", text="Página de notícias")
                trace("message", text="Digite a palavra da busca.", speak=True)
                self.assertIn("Digite a palavra da busca.", path.read_text(encoding="utf-8"))
            events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(["key", "reading", "message"], [event["type"] for event in events])
        self.assertEqual("Página de notícias", events[1]["text"])
        self.assertLessEqual(events[0]["time"], events[1]["time"])
        self.assertNotIn(get_ident(), writer_threads)

    def test_event_log_reports_write_failure_without_stalling_a_prompt(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "registro.jsonl"
            with (patch("app.json.dumps", side_effect=OSError("Sem espaço no disco")),
                  self.assertRaisesRegex(OSError, "Sem espaço no disco"), app.event_log(path) as trace):
                trace("key", key="0050")
                trace("message", text="Digite a palavra da busca.")

    def test_inhibited_x64_start_and_x86_catalog(self):
        with patch.object(sys, "argv", ["app.py"]), self.assertRaises(SystemExit) as failure:
            app.main()
        self.assertEqual(2, failure.exception.code)
        with (patch.object(sys, "maxsize", 2**31 - 1), patch.object(sys, "argv", ["app.py", "--ouvir-sons"]),
              patch("app.DvcsUI", return_value=nullcontext(Mock(audio=AudioSettings()))),
              patch("app.SoundCatalog") as catalog):
            self.assertEqual(0, app.main())
            catalog.return_value.assert_called_once()

    def test_startup_relays_browser_initialization_error(self):
        ui = Mock(audio=AudioSettings())
        ui.dvcs.sintAmbiente.return_value = ""
        with (patch.object(sys, "maxsize", 2**31 - 1), patch.object(sys, "argv", ["app.py"]),
              patch("app.DvcsUI", return_value=nullcontext(ui)),
              patch("app.Browser", side_effect=BrowserError("ChromeDriver ausente"))):
            self.assertEqual(1, app.main())
        ui.write.assert_any_call("ChromeDriver ausente")
        ui.key.assert_called_once()

    def test_startup_waits_for_t_unless_home_configured(self):
        dvcs = SimpleNamespace(**(vars(KEYS) | {"sintAmbiente": lambda *_: ""}))
        ui = Mock(audio=AudioSettings(), dvcs=dvcs)
        browser = Mock(capabilities={"browserName": "webview2", "browserVersion": "158"})
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            flags = ["app.py", "--google-webview2", "--dados", folder, "--sem-importar-dosvox"]
            with (patch.object(sys, "maxsize", 2**31 - 1), patch.object(sys, "argv", flags),
                  patch("app.DvcsUI", return_value=nullcontext(ui)), patch("app.WaveQueue"),
                  patch("app.Browser") as chrome, patch("app.ReadingWindow") as window,
                  patch("webview2.WebViewBrowser", return_value=nullcontext(browser)) as embedded):
                self.assertEqual(0, app.main())
                inbox = embedded.call_args.kwargs["downloads"]
                self.assertIsInstance(inbox, WebViewDownloads)
                embedded.assert_called_once_with(ROOT / "navegador/google/GoogleWebView.exe",
                                                 data / "perfil-google-webview2", downloads=inbox,
                                                 interactive_authentication=True, accept_language=DEFAULT_HTTP_LANGUAGE)
                chrome.assert_not_called()
                window.return_value.run.assert_called_once_with("")
                dvcs.sintAmbiente = lambda _, key: {"PAGINAINICIAL": "https://site.test/", "MARGEADOR": "200"}.get(key, "")
                self.assertEqual(0, app.main())
                window.return_value.run.assert_called_with("https://site.test/")
                self.assertEqual(window.call_args.args[1].cursor.margin, 200)
                with patch.object(sys, "argv", [*flags, "https://outra.test/"]):
                    self.assertEqual(0, app.main())
                    window.return_value.run.assert_called_with("https://outra.test/")

    def test_startup_prepares_the_dedicated_profile_without_opening_dvcs(self):
        data = Path("dados de teste")
        flags = ["app.py", "--preparar-perfil-chrome", "--dados", str(data)]
        with (patch.object(sys, "maxsize", 2**31 - 1), patch("app.prepare_chrome_profile") as prepare,
              patch("app.chrome_binary", side_effect=lambda root, explicit, **kwargs: explicit),
              patch("app.DvcsUI") as ui):
            with patch.object(sys, "argv", flags), self.assertRaises(SystemExit) as failure:
                app.main()
            self.assertEqual(2, failure.exception.code)
            with patch.object(sys, "argv", [*flags, "--chrome", "chrome.exe"]):
                self.assertEqual(0, app.main())
                prepare.assert_called_once_with("chrome.exe", data / "perfil-chrome", "https://accounts.google.com/")
                prepare.side_effect = OSError("Chrome indisponível")
                with self.assertRaises(SystemExit) as failure:
                    app.main()
                self.assertEqual(1, failure.exception.code)
        ui.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
