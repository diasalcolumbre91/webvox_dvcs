"""Verifica os contratos do adaptador WebView2 sem depender de um site público."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase, main
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from transporte import BrowserError
from dados_login import PASSWORD
from arquivos_web import WebViewDownloads
from sessao import ReadingSession
from webview2 import WebViewBrowser, WebViewProcess


class TransportTests(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory(prefix="webvox-teste-host-"))
        entry = Path(folder) / "host.py"
        entry.write_text(
            """
import json
import sys
import time

sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    reply = {"id": request["id"]}
    if method == "silence":
        continue
    if method == "slow":
        time.sleep(1)
    if method == "exit":
        break
    if method == "broken":
        print("{", flush=True)
        continue
    if method == "next":
        reply["id"] += 1
    if method == "previous":
        print(json.dumps({"id": request["id"] - 1, "result": None}), flush=True)
    if method == "failure":
        reply["error"] = {"message": "falha", "code": "example"}
    else:
        reply["result"] = request.get("body")
    print(json.dumps(reply, ensure_ascii=False), flush=True)
    if method == "close":
        break
""",
            encoding="utf-8",
        )
        self.driver = WebViewProcess(sys.executable, entry)
        self.addCleanup(self.driver.close)

    def test_round_trip_errors_and_response_id(self):
        self.assertEqual("Produção ágil", self.driver.request("previous", body="Produção ágil"))
        with self.assertRaisesRegex(BrowserError, "falha") as error:
            self.driver.request("failure")
        self.assertEqual("example", error.exception.code)
        for method in ("broken", "next"):
            with self.assertRaisesRegex(BrowserError, "resposta inválida"):
                self.driver.request(method)
        self.assertIsNone(self.driver.request("normal"))
        with self.assertRaisesRegex(BrowserError, "Tempo de resposta"):
            self.driver.request("silence", timeout=0)

    def test_reports_eof_and_closed_pipe(self):
        with self.assertRaisesRegex(BrowserError, "foi encerrado"):
            self.driver.request("exit")
        self.driver.close()
        with self.assertRaisesRegex(BrowserError, "foi encerrada"):
            self.driver.request("normal")

    def test_large_replies_preserve_order_and_yield_during_json_decoding(self):
        values = [{"name": "Notícia " + str(i), "value": "ç" * 64} for i in range(2000)]
        with patch("canal_webview2.sleep") as release:
            self.assertEqual(values, self.driver.request("normal", body=values))
        self.assertGreaterEqual(release.call_count, 10)
        release.assert_called_with(0.00005)

    def test_close_terminates_unresponsive_process(self):
        self.driver.close()
        process = Mock()
        process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired(["host"], 1), 0]
        self.driver.process = process
        with patch.object(self.driver, "request", side_effect=BrowserError("fechado")):
            self.driver.close()
            process.terminate.assert_called_once()
        self.driver.process.poll.return_value = 0

    def test_deadline_includes_pipe_write_and_late_responses_do_not_replace_the_next_one(self):
        self.driver.request("normal", body="pronto")
        with self.assertRaisesRegex(BrowserError, "Tempo de resposta"):
            self.driver.request("slow", timeout=.1)
        started = monotonic()
        with self.assertRaisesRegex(BrowserError, "Tempo de resposta"):
            self.driver.request("normal", body="a" * 524288, timeout=.1)
        self.assertLess(monotonic() - started, .4)
        self.assertEqual("fim", self.driver.request("normal", body="fim"))

    def test_deadline_includes_busy_channel_and_shutdown_unblocks_caller(self):
        with ThreadPoolExecutor(max_workers=1) as worker:
            response = worker.submit(self.driver.request, "silence", timeout=12)
            from windows_gui import wait_for
            wait_for(self.driver.lock.locked)
            started = monotonic()
            with self.assertRaisesRegex(BrowserError, "Tempo de resposta"):
                self.driver.request("normal", timeout=.05)
            self.assertLess(monotonic() - started, .3)
            self.driver.close()
            with self.assertRaises(BrowserError):
                response.result(timeout=1)
        self.assertFalse(self.driver.writer.is_alive())
        self.assertFalse(self.driver.reader.is_alive())


class BrowserTests(TestCase):
    def setUp(self):
        self.factory = self.enterContext(patch("webview2.WebViewProcess"))
        self.driver = self.factory.return_value
        self.driver.request.return_value = {"version": "158"}
        self.browser = self.enterContext(WebViewBrowser("host", "perfil"))
        self.item = {"node": 8, "document": "documento", "key": "elo", "href": "https://example.test/",
                     "kind": "link"}

    def test_navigation_progress_and_multiline_input(self):
        from carregamento import PageTransfer
        transfer = PageTransfer("https://example.test/", True)
        self.driver.request.side_effect = [
            {"pending": True, "received": 12, "total": 48}, {"status": 200}, {"value": True}, {"value": False}]
        self.browser.navigate("https://example.test/", transfer=transfer)
        self.assertEqual((12, 48), transfer.counts)
        editor = {**self.item, "inputType": "contenteditable"}
        self.browser.edit(editor, "a\nb")
        self.assertIn("insertText", self.driver.request.call_args.kwargs["script"])
        with self.assertRaises(BrowserError):
            self.browser.edit(editor, "x")

    def test_navigation_commands_and_capabilities(self):
        self.assertEqual("158", self.browser.capabilities["browserVersion"])
        self.assertEqual("webview2", self.browser.handle())
        self.driver.request.return_value = {"error": None, "status": 200}
        self.browser.navigate("https://www.google.com/")
        self.browser.reload()
        self.browser.back()
        self.driver.request.assert_has_calls([
            call("navigate", url="https://www.google.com/"), call("reload"), call("back"),
        ])
        with self.assertRaisesRegex(BrowserError, "inválido"):
            self.browser.navigate("https://[")
        with self.assertRaisesRegex(BrowserError, "HTTP ou HTTPS"):
            self.browser.navigate("ftp://example.test")
        self.driver.request.return_value = {"error": "ConnectionReset", "status": 0}
        with self.assertRaisesRegex(BrowserError, "ConnectionReset"):
            self.browser.reload()
        self.driver.request.return_value = {"error": "ErrorHttpInvalidServerResponse", "status": 429}
        self.browser.navigate("https://www.google.com/")

    def test_initialization_failures_close_host(self):
        for reply in ({}, BrowserError("host indisponível"), OSError("conexão encerrada")):
            if isinstance(reply, Exception):
                self.driver.request.side_effect = reply
            else:
                self.driver.request.return_value = reply
            with self.assertRaises(BrowserError):
                WebViewBrowser("host", "perfil")
        self.assertEqual(3, self.driver.close.call_count)

    def test_shutdown_during_handshake_does_not_reinstall_the_host(self):
        fresh = self.factory.return_value = Mock()
        def shutdown(*args, **options):
            self.browser.close()
            return {"version": "159"}
        fresh.request.side_effect = shutdown
        with self.assertRaisesRegex(BrowserError, "encerrado"):
            self.browser.driver.connect()
        self.assertFalse(self.browser.driver.connected)
        fresh.close.assert_called_once()
        self.assertEqual(1, self.browser.driver.generation)

    def test_reopen_only_on_dead_process_with_same_profile_and_configuration(self):
        from carregamento import PageTransfer
        transfer = PageTransfer("https://example.test/", True)
        replacement = Mock()
        self.factory.return_value = replacement
        for code in ("browser process failed", "transport closed"):
            self.driver.request.side_effect = BrowserError("morreu", code)
            replacement.request.side_effect = [{"version": "159"}, {"status": 200}]
            self.browser.navigate("https://example.test/", transfer=transfer)
            self.factory.assert_called_with("host", "perfil")
            self.assertEqual([call("init"), call("transfer", url="https://example.test/")],
                             replacement.request.call_args_list[-2:])
            self.driver = replacement
            replacement = self.factory.return_value = Mock()
        self.driver.request.side_effect = BrowserError("rede", "navigation failed")
        with self.assertRaisesRegex(BrowserError, "rede"):
            self.browser.navigate("https://example.test/")
        replacement.request.assert_not_called()

    def test_recover_reader_position_and_history_without_repeating_actions(self):
        def document(name, *labels):
            return {"document": name, "url": f"https://example.test/{name}", "version": name,
                    "items": [dict(id=label, key=label, text=label) for label in labels]}

        old = document("old", "Origem", "Elo")
        current = document("page", "Início", "Linha")
        new = dict(document("page", "Início", "Nova", "Linha"), document="restaurado")
        session = ReadingSession(self.browser, Mock())
        self.driver.request.side_effect = [old, current, BrowserError("fechado", "renderer exited")]
        session.refresh()
        session.cursor.move(1)
        session.refresh(observe_navigation=True)
        session.cursor.move(1)
        replacement = self.factory.return_value = Mock()
        replacement.request.side_effect = [{"version": "159"}, {}, new, {}, old]
        session.apply(self.browser.snapshot(since="page"), observe_navigation=True)
        self.assertEqual(2, session.cursor.index)
        self.assertEqual("Linha", session.cursor.current["text"])
        self.assertEqual(1, len(session.history))
        session.trace.assert_any_call("browser_recovered", reason="renderer exited", restored=True)
        self.assertTrue(session.back())
        self.assertEqual("Elo", session.cursor.current["text"])
        self.assertEqual(["init", "navigate", "snapshot", "navigate", "snapshot"],
                         [step.args[0] for step in replacement.request.call_args_list])
        self.assertIn("webvox.reader", replacement.request.call_args_list[2].kwargs["script"])
        self.assertNotIn("script", replacement.request.call_args_list[4].kwargs)
        replacement.request.assert_any_call("navigate", url=old["url"])
        self.driver.close.assert_called_once()

    def test_transient_delay_does_not_discard_the_page_and_permanent_failure_is_bounded(self):
        page = {"url": "https://example.test/", "version": "v1"}
        slow = BrowserError("ocupado", "timeout")
        self.driver.request.side_effect = [page, slow, None, slow, slow, slow]
        self.browser.snapshot()
        with self.assertRaises(BrowserError):
            self.browser.snapshot(since="v1")
        self.assertIsNone(self.browser.snapshot(since="v1"))
        self.assertTrue(self.driver.request.call_args.kwargs["observing"])
        for _ in range(2):
            with self.assertRaises(BrowserError) as failure:
                self.browser.snapshot(since="v1")
            self.assertEqual("transport timeout", failure.exception.code)
        self.assertEqual(1, self.factory.call_count)
        replacement = self.factory.return_value = Mock()
        replacement.request.side_effect = [{"version": "158"}, {}, page, BrowserError("fim", "transport closed")]
        self.assertEqual("timeout", self.browser.snapshot(since="v1")["recovered"])
        self.assertIsNone(self.browser.snapshot(since="v1"))
        self.assertEqual(2, self.factory.call_count)
        replacement.request.side_effect = [None, BrowserError("fim", "transport closed")]
        self.assertIsNone(self.browser.snapshot(since="v1"))
        fresh = self.factory.return_value = Mock()
        fresh.request.side_effect = [{"version": "159"}, {}, page]
        self.assertEqual("transport closed", self.browser.snapshot(since="v1")["recovered"])
        self.assertEqual(3, self.factory.call_count)

    def test_discard_unresponsive_host_only_when_cancellation_cannot_get_through(self):
        self.driver.request.side_effect = BrowserError("erro", "invalid request")
        with self.assertRaisesRegex(BrowserError, "erro"):
            self.browser.stop_loading()
        self.driver.close.assert_not_called()
        self.driver.request.side_effect = BrowserError("travado", "transport timeout")
        self.assertTrue(self.browser.stop_loading())
        self.assertFalse(self.browser.driver.connected)
        self.driver.close.assert_called_once()
        fresh = self.factory.return_value = Mock()
        fresh.request.side_effect = [{"version": "158"}, {}]
        self.browser.navigate("https://example.test/origem")
        self.assertEqual([call("init"), call("navigate", url="https://example.test/origem")],
                         fresh.request.call_args_list)

    def test_explicit_cancellation_does_not_repeat_a_partially_sent_address(self):
        def aborted(*args, **kwargs):
            self.browser.driver.disconnect()
            raise BrowserError("interrompido", "transport closed")
        self.driver.request.side_effect = aborted
        with self.assertRaisesRegex(BrowserError, "interrompido"):
            self.browser.navigate("https://example.test/destino")
        self.factory.assert_called_once()

    def test_recovery_lost_frame_and_download_do_not_lock_the_keyboard(self):
        inbox = WebViewDownloads(Path("downloads"))
        inbox.collect([{"state": "started", "id": "1", "name": "Arquivo", "mime": None}])
        self.browser.downloads = inbox
        pending = inbox.current
        page = {"url": "https://example.test/", "items": [], "version": "1"}
        self.driver.request.side_effect = [page, [], {"value": 0}, 1, BrowserError("fim", "transport closed")]
        self.browser.snapshot()
        self.browser.enter_frame(self.item)
        self.driver.request.side_effect = [BrowserError("fim", "transport closed"), {"version": "1"}, {},
                                           page, [], page, []]
        recovered = self.browser.snapshot(since="frame")
        self.assertEqual("transport closed", recovered["recovered"])
        self.assertEqual((), recovered["frames"])
        self.assertTrue(pending.finished)
        self.assertIsNone(inbox.current)

    def test_reload_and_navigation_after_repeated_timeouts(self):
        address = "https://example.test/"
        self.driver.request.side_effect = [{"url": address}, BrowserError("fim", "transport closed"),
                                           {"version": "158"}, {}]
        self.browser.snapshot()
        self.browser.reload()
        self.driver.request.assert_called_with("navigate", url=address)
        for operation in (self.browser.reload, lambda: self.browser.navigate(address)):
            self.driver.request.side_effect = [BrowserError("tempo", "timeout"), BrowserError("tempo", "timeout"),
                                               {"version": "158"}, {}]
            for _ in range(2):
                with self.assertRaises(BrowserError):
                    self.browser.snapshot(since="v")
            operation()
            self.driver.request.assert_called_with("navigate", url=address)

    def test_broken_transport_does_not_replay_click_or_reopen_after_close(self):
        self.driver.request.side_effect = BrowserError("fim", "transport closed")
        with self.assertRaises(BrowserError):
            self.browser.click(self.item)
        with self.assertRaises(BrowserError):
            self.browser.snapshot(since="first")
        self.factory.assert_called_once()
        self.factory.side_effect = FileNotFoundError("sem conector")
        with self.assertRaisesRegex(BrowserError, "iniciar o conector"):
            self.browser.navigate("https://example.test/")
        self.browser.close()
        with self.assertRaisesRegex(BrowserError, "encerrada"):
            self.browser.navigate("https://example.test/")
        self.assertEqual(2, self.factory.call_count)

    def test_media_sends_the_script_and_arguments_using_the_native_command(self):
        self.driver.request.return_value = {"status": "paused"}
        self.assertEqual({"status": "paused"}, self.browser.media_action("return arguments[0];", "é um teste"))
        request = self.driver.request.call_args
        self.assertEqual(("media",), request.args)
        self.assertEqual(5, request.kwargs["timeout"])
        self.assertIn(json.dumps(["é um teste"]), request.kwargs["script"])

    def test_interactive_authentication_is_explicit_and_uses_the_private_pipe(self):
        with WebViewBrowser("host", "perfil", interactive_authentication=True, accept_language="fr-CA,fr;q=0.5") as browser:
            self.driver.request.assert_called_with("init", interactiveAuthentication=True, acceptLanguage="fr-CA,fr;q=0.5")
            self.driver.request.return_value = {"id": 6, "origin": "https://example.test", "rejected": False}
            self.assertEqual(6, browser.authentication()["id"])
            browser.answer_authentication(6, "conta", "senha")
            self.driver.request.assert_called_with("answerAuthentication", authenticationId=6,
                                                   username="conta", password="senha")
            browser.answer_authentication(6)
            self.driver.request.assert_called_with("answerAuthentication", authenticationId=6,
                                                   username=None, password=None)

    def test_script_and_snapshot_preserve_arguments_and_revision(self):
        self.driver.request.side_effect = [False, {"version": "versão 2", "url": "https://example.test/"}, None]
        page = self.browser.snapshot(since="versão 1")
        self.assertEqual("webview2", page["tab"])
        self.assertEqual((), page["frames"])
        self.assertIsNone(self.browser.snapshot(since="versão 2"))
        script = self.driver.request.call_args_list[-3].kwargs["script"]
        self.assertIn("webvox.reader", script)
        self.assertNotIn("script", self.driver.request.call_args.kwargs)
        self.assertEqual(["versão 2", True], self.driver.request.call_args.kwargs["parameters"])
        with patch("webview2.monotonic", side_effect=[0, 26]):
            with self.assertRaisesRegex(BrowserError, "ainda não está pronto"):
                self.browser.snapshot()

    def test_partial_updates_do_not_change_the_old_map_and_require_exact_version(self):
        initial = {"url": "https://example.test", "version": "v1", "items": [{"id": n} for n in "ABC"]}
        change = {"url": initial["url"], "version": "v2", "baseVersion": "v1",
                  "items": [[0, 1], {"id": "D"}, {"id": "E"}, [2, 3]]}
        self.driver.request.side_effect = [initial, change.copy(), change.copy(), initial]
        old = self.browser.snapshot()
        new = self.browser.snapshot(since="v1")
        self.assertEqual(list("ADEC"), [row["id"] for row in new["items"]])
        self.assertEqual(list("ABC"), [row["id"] for row in old["items"]])
        self.assertNotIn("baseVersion", new)
        self.assertEqual(old, self.browser.snapshot(since="v2"))
        self.assertFalse(self.driver.request.call_args.kwargs["observing"])
        for interval in ([0], [-1, 1], [0, 4], [1, True], [2, 2]):
            self.driver.request.side_effect = [dict(change, items=[interval])]
            with self.assertRaisesRegex(BrowserError, "Intervalo"):
                self.browser.snapshot(since="v1")
        self.driver.request.side_effect = [change]
        with self.assertRaisesRegex(BrowserError, "mapa completo"):
            self.browser.snapshot()

    def test_snapshots_deliver_download_events_even_when_the_document_is_unchanged(self):
        inbox = WebViewDownloads(Path("arquivos-recebidos"))
        event = {"id": "12345678-0000-4000-8000-123456789abc", "name": "amostra.bin", "mime": None}
        self.driver.request.return_value = {"version": "158"}
        with WebViewBrowser("host", "perfil", downloads=inbox) as browser:
            self.driver.request.assert_called_with("init", downloadDirectory=str(inbox.directory.resolve()))
            self.driver.request.side_effect = [
                {"version": "página 1"}, [dict(event, state="started")],
                None, [dict(event, state="completed")],
            ]
            self.assertTrue(browser.snapshot()["download_started"])
            self.assertIsNone(browser.snapshot(since="página 1"))
            self.assertEqual(inbox.directory / event["id"], inbox.ready.get_nowait().path)

    def test_http_link_progress_and_specific_download_cancel(self):
        from carregamento import PageTransfer
        transfer = PageTransfer("https://example.test/link", True)
        self.driver.request.side_effect = [
            {"navigationId": "1"}, {"value": None},
            {"navigationId": "2", "ready": True, "progress": {"received": 80, "total": 160}}, None]
        self.browser.activate_link(self.item, transfer=transfer)
        self.assertEqual((80, 160), transfer.counts)
        self.browser.cancel_download("id")
        self.driver.request.assert_called_with("cancelDownload", downloadId="id", timeout=2)

    def test_link_wait_uses_the_last_revision_without_fixed_sleep(self):
        before = {"revision": 12, "navigationId": "1", "url": "https://example.test/"}
        self.driver.request.side_effect = [
            {**before, "revision": 13, "navigationId": "2", "ready": False},
            {**before, "revision": 14, "navigationId": "2", "ready": True},
        ]
        with patch("webview2.sleep") as pause:
            self.browser._wait_for_action(before)
        self.driver.request.assert_has_calls([call("state", timeout=2, sinceRevision=12),
                                              call("state", timeout=2, sinceRevision=13)])
        pause.assert_not_called()

    def test_download_stops_waiting_for_page_navigation(self):
        initial = {"navigationId": "1", "url": "https://example.test/", "downloadRevision": 4}
        attachment = {**initial, "navigationId": "2", "downloadRevision": 5, "error": "OperationCanceled"}
        self.driver.request.side_effect = [initial, {"value": None}, attachment,
                                           {**attachment, "download": True}]
        self.assertFalse(self.browser.activate_link(self.item))
        self.browser.navigate("https://example.test/anexo")
        self.assertEqual(["state", "execute", "state", "navigate"],
                         [request.args[0] for request in self.driver.request.call_args_list[-4:]])

    def test_direct_download_does_not_leave_the_active_frame(self):
        self.driver.request.side_effect = [{"value": 0}, 5, {"download": True, "error": "OperationCanceled"}]
        self.browser.enter_frame({**self.item, "kind": "frame", "key": "quadro"})
        self.browser.navigate("https://example.test/anexo")
        self.assertEqual(("quadro",), self.browser.frames)

    def test_a_canceled_navigation_can_be_followed_by_a_download_event(self):
        self.browser.downloads = Mock()
        initial = {"navigationId": "1", "url": "https://example.test/", "downloadRevision": 4}
        canceled = {**initial, "navigationId": "2", "error": "ConnectionAborted"}
        self.driver.request.side_effect = [initial, {"value": None}, canceled, {**canceled, "downloadRevision": 5}]
        with patch("webview2.sleep") as idle:
            self.assertFalse(self.browser.activate_link(self.item))
        idle.assert_called_once_with(0.025)

    def test_click_fill_select_and_reset(self):
        self.driver.request.return_value = {"value": None}
        self.assertFalse(self.browser.click(self.item))
        self.assertTrue(self.driver.request.call_args.kwargs["followNewWindow"])
        self.browser.set_toggle(self.item, False)
        self.assertIn('[8, "documento", false]', self.driver.request.call_args.kwargs["script"])
        self.assertTrue(self.driver.request.call_args.kwargs["followNewWindow"])
        test_input = {**self.item, "inputType": "date"}
        with self.assertRaisesRegex(BrowserError, "formato aceito"):
            self.browser.edit(test_input, "31-12-2026")
        self.driver.request.return_value = {"value": True}
        self.browser.edit(test_input, "2026-12-31")
        self.assertIn('[8, "documento", "2026-12-31"]', self.driver.request.call_args.kwargs["script"])
        self.browser.select(self.item)
        self.assertIn("node.selected", self.driver.request.call_args.kwargs["script"])
        self.driver.request.return_value = {"value": 25}
        self.assertEqual(25, self.browser.reset_form(self.item))
        self.driver.request.return_value = None
        with self.assertRaisesRegex(BrowserError, "elemento mudou"):
            self.browser.click(self.item)

    def test_text_edit_confirms_target_and_does_not_retry_a_rejected_password(self):
        self.driver.request.side_effect = [{"value": True}, {"value": False}, None]
        self.browser.edit({**self.item, "inputType": "email"}, "user@example.invalid")
        script = self.driver.request.call_args.kwargs["script"]
        self.assertIn("insertText", script)
        self.assertNotRegex(script, r"\bnode\.value\s*=(?!=)")
        secret = {**self.item, "inputType": "password"}
        with self.assertRaisesRegex(BrowserError, "preencher o campo") as failure:
            self.browser.edit(secret, PASSWORD)
        self.assertNotIn(PASSWORD, str(failure.exception))
        with self.assertRaisesRegex(BrowserError, "elemento mudou"):
            self.browser.edit(secret, "")

    def test_login_click_waits_for_navigation_once(self):
        self.driver.request.side_effect = [
            {"navigationId": "1"}, {"value": None}, {"navigationId": "2", "ready": True},
        ]
        self.assertIsNone(self.browser.submit({**self.item, "loginButton": True}))
        self.assertEqual(["state", "execute", "state"], [c.args[0] for c in self.driver.request.call_args_list[-3:]])

    def test_file_input_accepts_an_existing_absolute_path_and_sends_the_selected_field(self):
        field = {**self.item, "inputType": "file"}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "arquivo de revisão.bin"
            for invalid in ("arquivo relativo.bin", str(path), folder):
                with self.assertRaisesRegex(BrowserError, "caminho absoluto de um arquivo existente"):
                    self.browser.edit(field, invalid)
            path.write_bytes(b"arquivo")
            self.browser.edit(field, str(path))
            self.driver.request.assert_called_with("selectFile", node=8, documentId="documento", filePath=str(path.resolve()))
            self.driver.request.side_effect = [{"value": 0}, 5, None]
            self.browser.enter_frame({**self.item, "kind": "frame", "key": "quadro"})
            self.browser.edit(field, str(path))
            self.driver.request.assert_called_with("selectFile", node=8, documentId="documento",
                                                   filePath=str(path.resolve()), frameId=5)

    def test_submit_returns_validation_message_or_waits_for_navigation(self):
        initial = {"navigationId": "1", "url": "https://example.test/"}
        arrived = {**initial, "navigationId": "2", "ready": True}
        self.driver.request.side_effect = [initial, {"value": "Campo obrigatório."}, initial, {}, arrived]
        self.assertEqual("Campo obrigatório.", self.browser.submit(self.item))
        self.assertIsNone(self.browser.submit(self.item))
        script = self.driver.request.call_args_list[-2].kwargs["script"]
        self.assertEqual(1, script.count("node.click()"))
        self.assertNotIn("requestSubmit", script)

    def test_link_waits_for_document_and_matches_recreated_nodes(self):
        initial = {"navigationId": "1", "url": "https://example.test/"}
        loading = {**initial, "navigationId": "2", "url": "https://example.test/resultados", "ready": False}
        document_ready = {**loading, "ready": True, "completed": False}
        self.driver.request.side_effect = [initial, loading, document_ready]
        updated = {**self.item, "node": 9}
        stale = BrowserError("mudou", "stale element reference")
        with (patch.object(self.browser, "snapshot", return_value={"document": "documento", "items": [updated]}),
              patch.object(self.browser, "click", side_effect=[stale, False]) as click):
            self.assertFalse(self.browser.activate_link(self.item))
            self.assertEqual([call(self.item), call(updated)], click.call_args_list)

    def test_link_refuses_other_document_or_other_errors(self):
        self.driver.request.return_value = {"navigationId": "1", "url": "https://example.test/"}
        with patch.object(self.browser, "snapshot", return_value={"document": "outro", "items": []}):
            for error in (BrowserError("mudou", "stale element reference"), BrowserError("sem rede")):
                with patch.object(self.browser, "click", side_effect=error):
                    with self.assertRaises(BrowserError):
                        self.browser.activate_link(self.item)

    def test_wait_distinguishes_no_navigation_from_unfinished_document(self):
        initial = {"navigationId": "1", "url": "https://example.test/"}
        self.driver.request.return_value = initial
        with patch("webview2.monotonic", side_effect=[0, .25]):
            self.assertIsNone(self.browser._wait_for_action(initial))
        self.driver.request.return_value = {**initial, "navigationId": "2", "ready": False}
        with patch("webview2.monotonic", side_effect=[0, 15]):
            with self.assertRaisesRegex(BrowserError, "não concluiu"):
                self.browser._wait_for_action(initial)

    def test_stop_loading_and_single_tab(self):
        self.browser.stop_loading()
        self.driver.request.assert_called_with("stop", timeout=0.25)
        self.browser.focus_frames(())
        self.browser.close_tab(self.browser.handle())
        with self.assertRaisesRegex(BrowserError, "única janela"):
            self.browser.close_tab("outra")

    def test_original_source_decodes_the_original_bytes_in_the_active_document(self):
        self.driver.request.return_value = {"body": "YcOnw6Nv", "charset": "windows-1252", "length": 4}
        url = "https://example.test/index"
        self.assertEqual(b"a\xe7\xe3o", self.browser.original_source(expected_url=url))
        self.driver.request.assert_called_with("originalSource", url=url, timeout=15)
        for response in ({"body": "!", "charset": "utf-8"}, {"body": "77+9", "charset": "utf-8"},
                         {"body": "YQ==", "charset": "utf-8", "length": 2}, {"body": "YQ==", "charset": "desconhecida"}):
            self.driver.request.return_value = response
            with self.assertRaisesRegex(BrowserError, "codificação não pôde"):
                self.browser.original_source()
        self.driver.request.side_effect = [{"value": 0}, 5, {"body": "/w==", "binary": True}]
        self.browser.enter_frame({**self.item, "kind": "frame", "key": "quadro"})
        self.assertEqual(b"\xff", self.browser.original_source(expected_url=url))
        self.driver.request.assert_called_with("originalSource", url=url, timeout=15, frameId=5)

    def test_enters_nested_frames_by_position_and_restores_the_saved_path(self):
        outer = {**self.item, "kind": "frame", "key": "externo"}
        inner = {**outer, "key": "interno"}
        self.driver.request.side_effect = [
            {"items": [outer]}, {"value": 1}, 30,
            {"items": [inner]}, {"value": 0}, 31,
            {"items": []}, {"error": None, "status": 200},
        ]
        self.browser.focus_frames(("externo", "interno"))
        self.assertEqual(("externo", "interno"), self.browser.frames)
        self.driver.request.assert_any_call("frame", index=1)
        self.driver.request.assert_any_call("frame", index=0, frameId=30)
        self.assertEqual(("externo", "interno"), self.browser.snapshot()["frames"])
        self.assertEqual(31, self.driver.request.call_args.kwargs["frameId"])
        self.browser.back()
        self.driver.request.assert_called_with("back", frameId=31)

        self.driver.request.side_effect = [{"error": None, "status": 200}, {"items": [outer]},
                                           {"value": 1}, 40, {"items": [inner]}, {"value": 0}, 41]
        self.browser.reload()
        self.driver.request.assert_called_with("frame", index=0, frameId=40)
        self.assertEqual(("externo", "interno"), self.browser.frames)

    def test_removed_frame_resumes_at_the_nearest_live_parent(self):
        outer = {**self.item, "kind": "frame", "key": "externo"}
        inner = {**outer, "key": "interno"}
        self.driver.request.side_effect = [{"value": 1}, 30, {"value": 0}, 31,
                                           BrowserError("Destruído", "no such frame"),
                                           {"items": [], "version": "pai"}]
        self.browser.enter_frame(outer)
        self.browser.enter_frame(inner)
        self.assertEqual(("externo",), self.browser.snapshot(since="filho")["frames"])
        self.assertEqual(30, self.driver.request.call_args.kwargs["frameId"])

        self.driver.request.side_effect = [{"error": None, "status": 200}]
        self.browser.navigate("https://example.test/novo")
        self.assertEqual((), self.browser.frames)

    def test_frame_errors_do_not_leave_an_invalid_focus(self):
        outer = {**self.item, "kind": "frame", "key": "externo"}
        self.driver.request.side_effect = [{"value": None}, {"value": 0}, "id errado", {"items": []}]
        with self.assertRaisesRegex(BrowserError, "saiu da página"):
            self.browser.enter_frame(outer)
        with self.assertRaisesRegex(BrowserError, "quadro inválido"):
            self.browser.enter_frame(outer)
        with self.assertRaisesRegex(BrowserError, "saiu da página"):
            self.browser.focus_frames(("externo",))
        self.assertEqual((), self.browser.frames)

    def test_link_navigation_recovers_when_the_frame_disappears(self):
        frame = {**self.item, "kind": "frame", "key": "externo"}
        before = {"navigationId": "1", "url": "https://example.test/quadro", "topNavigationId": "2"}
        target = {"navigationId": "3", "url": "https://example.test/", "ready": True, "completed": True}
        self.driver.request.side_effect = [{"value": 0}, 30, before, {"value": None},
                                           BrowserError("Destruído", "no such frame"), target]
        self.browser.enter_frame(frame)
        self.assertFalse(self.browser.activate_link(self.item))
        self.assertEqual((), self.browser.frames)

    def test_dialog_can_be_read_accepted_and_dismissed(self):
        self.driver.request.return_value = "Confirmar a operação?"
        self.assertEqual("Confirmar a operação?", self.browser.alert())
        self.browser.answer_alert(True)
        self.browser.answer_alert(False)
        self.driver.request.assert_has_calls([call("alert"), call("acceptAlert"), call("dismissAlert")])


if __name__ == "__main__":
    main()
