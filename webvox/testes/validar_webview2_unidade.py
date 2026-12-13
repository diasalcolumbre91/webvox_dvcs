"""Verifica os contratos do adaptador WebView2 sem depender de um site público."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from transporte import BrowserError
from arquivos_web import WebViewDownloads
from webview2 import WebViewBrowser, WebViewProcess


class TransportTests(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory(prefix="webvox-teste-host-"))
        entry = Path(folder) / "host.py"
        entry.write_text(
            """
import json
import sys

sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    reply = {"id": request["id"]}
    if method == "silence":
        continue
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
        self.browser.show_window()
        self.driver.request.assert_has_calls([
            call("navigate", url="https://www.google.com/"), call("reload"), call("back"), call("show"),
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
        for reply in ({}, BrowserError("host indisponível")):
            if isinstance(reply, Exception):
                self.driver.request.side_effect = reply
            else:
                self.driver.request.return_value = reply
            with self.assertRaises(BrowserError):
                WebViewBrowser("host", "perfil")
        self.assertEqual(2, self.driver.close.call_count)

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
        script = self.driver.request.call_args.kwargs["script"]
        self.assertIn("webvox.reader", script)
        self.assertIn('["vers\\u00e3o 2"]', script)
        with patch("webview2.monotonic", side_effect=[0, 26]):
            with self.assertRaisesRegex(BrowserError, "ainda não está pronto"):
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
        self.assertIn('[8, "documento", "2026-12-31", true]', self.driver.request.call_args.kwargs["script"])
        self.browser.select(self.item)
        self.assertIn("node.selected", self.driver.request.call_args.kwargs["script"])
        self.driver.request.return_value = {"value": 25}
        self.assertEqual(25, self.browser.reset_form(self.item))
        self.driver.request.return_value = None
        with self.assertRaisesRegex(BrowserError, "elemento mudou"):
            self.browser.click(self.item)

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
        self.assertIn("requestSubmit", self.driver.request.call_args_list[-2].kwargs["script"])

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

    def test_operations_that_need_the_native_window_or_chrome(self):
        self.browser.stop_loading()
        self.driver.request.assert_called_with("stop", timeout=2)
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
