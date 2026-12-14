"""Valida extração e interações do ChromeDriver com páginas locais."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from driver import Browser, BrowserError
from arquivos_web import ChromeDownloads
from buscador import BatchPages
from desktop_gui import isolated_desktop
from windows_gui import wait_for
from leitura import CONTROLS
from preferencias import proxy_capability
from sessao import ReadingSession
from validar_executavel import EMBEDDED_SOURCE, search_provider
from dados_login import CODE, PASSWORD
from validar_login import exercise_form


class FixtureHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "http://pagina-proxy.test/privado":
            accepted = self.headers.get("Proxy-Authorization") == "Basic dGVzdGU6dGVzdGU="
            content = b"<title>Proxy autenticado</title>" if accepted else b"<title>Proxy restrito</title>"
            self.send_response(200 if accepted else 407)
            self.send_header("Content-Type", "text/html")
            if not accepted:
                self.send_header("Proxy-Authenticate", 'Basic realm="Proxy local"')
            self.end_headers()
            self.wfile.write(content)
        elif self.path == "http://pagina-proxy.test/":
            content = b"<title>Pagina recebida pelo proxy</title><p>Origem HTTP local.</p>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        elif self.path == "/anexo-teste":
            contents = b"Arquivo original\x00\xff"
            self.send_response(200)
            self.send_header("Content-Type", "application/x-webvox")
            self.send_header("Content-Length", str(len(contents)))
            self.send_header("Content-Disposition", "attachment; filename=relatorio.bin")
            self.end_headers()
            self.wfile.write(contents)
        else:
            super().do_GET()

    def handle(self):
        try:
            super().handle()
        except ConnectionResetError:
            # O Chrome pode fechar uma conexão antecipada sem enviar a requisição.
            return

    def log_message(self, *_):
        pass


class BrowserIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(FixtureHandler, directory=ROOT / "testes" / "paginas")
        )
        cls.server_thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        cls.browser = Browser()
        cls.addClassCleanup(cls.browser.close)
        print("Chrome", cls.browser.capabilities["browserVersion"], cls.browser.capabilities["chrome"]["chromedriverVersion"])

    def test_reading_and_links(self):
        session = ReadingSession(self.browser, lambda *_args, **_kwargs: None)
        session.open(self.origin("inicio.html"))
        cursor = session.cursor
        self.assertEqual("Página estática de teste", cursor.current["text"])
        self.assertEqual("Primeiro cabeçalho", cursor.move(1)["text"])
        self.assertEqual("Primeiro parágrafo com trecho em negrito.", cursor.move(1)["text"])
        self.assertEqual("Segundo parágrafo de leitura.", cursor.move(1)["text"])
        self.assertEqual("text", cursor.move(-1)["kind"])
        self.assertEqual("heading", cursor.move(-1)["kind"])
        link = cursor.move(1, {"link"})
        before = session.save()
        self.browser.click(link)
        session.refresh_after_action(before)
        self.assertEqual("Formulário dinâmico de teste", cursor.current["text"])
        self.assertTrue(session.back())
        self.assertEqual(link["text"], cursor.current["text"])
        texts = [item["text"] for item in cursor.page["items"]]
        self.assertFalse(any("Texto oculto" in text for text in texts))

    def test_media_keys_pause_and_resume_in_an_active_frame(self):
        script = (ROOT / "midia.js").read_text(encoding="utf-8")
        with search_provider() as server, Browser() as browser:
            browser.navigate(f"http://127.0.0.1:{server.server_port}/midia")
            page = browser.snapshot()
            browser.enter_frame(next(item for item in page["items"] if item["kind"] == "frame"))
            page = browser.snapshot()
            args = (script, page["document"], page["url"])
            self.assertEqual("playing", browser.media_action(*args, "toggle", 0)["status"])
            self.assertEqual("paused", browser.media_action(*args, "toggle", 0)["status"])
            self.assertEqual(10, browser.media_action(*args, "seek", 10)["position"])
            self.assertTrue(browser.media_action(*args, "mute", 0)["muted"])
            self.assertEqual(60, browser.media_action(*args, "volume", 10)["volume"])

    def test_webdriver_uses_the_configured_http_proxy(self):
        settings = {"COMPROXY": "S", "ENDERPROXY": "127.0.0.1", "PORTAPROXY": str(self.server.server_port)}
        proxy = proxy_capability(lambda _, key: settings.get(key, ""), ROOT, self.fail)
        with Browser(proxy=proxy) as browser:
            browser.navigate("http://pagina-proxy.test/")
            page = browser.snapshot()
        self.assertEqual("Pagina recebida pelo proxy", page["items"][0]["text"])
        self.assertEqual(200, page["status"])

    def test_chrome_resumes_authenticated_navigation_and_preserves_the_original_command(self):
        with search_provider() as server, Browser(interactive_authentication=True) as browser:
            target = f"http://127.0.0.1:{server.server_port}/auth/entrar"
            with ThreadPoolExecutor() as worker:
                future = worker.submit(browser.navigate, target)
                for rejected, password in ((False, "senha-incorreta"), (True, "senha-de-teste")):
                    wait_for(browser.authentication_pending, timeout=6)
                    prompt = browser.authentication()
                    self.assertEqual(f"http://127.0.0.1:{server.server_port}", prompt["origin"])
                    self.assertEqual(rejected, prompt["rejected"])
                    self.assertFalse(prompt["proxy"])
                    browser.answer_authentication(prompt["id"], "conta-de-teste", password)
                future.result(timeout=6)
            self.assertEqual("Conta autenticada", browser.snapshot()["items"][0]["text"])
            self.assertEqual(200, browser.snapshot()["status"])

    def test_chrome_authenticates_the_proxy_at_its_own_origin(self):
        endpoint = f"127.0.0.1:{self.server.server_port}"
        proxy = {"proxyType": "manual", "httpProxy": endpoint}
        with Browser(proxy=proxy, interactive_authentication=True) as browser, ThreadPoolExecutor() as worker:
            future = worker.submit(browser.navigate, "http://pagina-proxy.test/privado")
            wait_for(browser.authentication_pending, timeout=6)
            prompt = browser.authentication()
            self.assertTrue(prompt["proxy"])
            self.assertEqual(f"http://{endpoint}", prompt["origin"])
            browser.answer_authentication(prompt["id"], "teste", "teste")
            future.result(timeout=6)
            self.assertEqual("Proxy autenticado", browser.snapshot()["items"][0]["text"])

    def test_chrome_can_cancel_authentication_and_still_limits_unanswered_navigation(self):
        with search_provider() as server, Browser(interactive_authentication=True) as browser, ThreadPoolExecutor() as worker:
            future = worker.submit(browser.navigate, f"http://127.0.0.1:{server.server_port}/auth/cancelar")
            wait_for(browser.authentication_pending, timeout=6)
            prompt = browser.authentication()
            browser.answer_authentication(prompt["id"])
            future.result(timeout=6)
            self.assertEqual(401, browser.snapshot()["status"])
            with self.assertRaisesRegex(BrowserError, "não está aguardando"):
                browser.authentication()
            with self.assertRaisesRegex(BrowserError, "pedido de autenticação"):
                browser.answer_authentication(prompt["id"])
            expired = Event()
            with self.assertRaisesRegex(BrowserError, "carregamento a tempo"):
                with browser.challenger.navigation_deadline(expired.set, seconds=0.01):
                    self.assertTrue(expired.wait(2))

    def test_reading_jump_counts_visible_paragraphs_and_line_breaks(self):
        session = ReadingSession(self.browser, lambda *_args, **_kwargs: None)
        session.open(self.origin("inicio.html"))
        self.browser.execute("document.body.innerHTML = '<p hidden>Oculto</p>' + "
                             "'<p>Parágrafo inicial.</p>'.repeat(9) + "
                             "'<p>Décimo.<br>Depois da quebra.</p><p>Décimo primeiro.</p>'; ")
        session.refresh()
        cursor = session.cursor
        self.assertEqual("Depois da quebra.", cursor.jump_paragraphs(1)["text"])
        self.assertEqual("P", cursor.current["htmlTag"])
        self.assertEqual("Página estática de teste", cursor.jump_paragraphs(-1)["text"])
        self.assertEqual("Depois da quebra.", cursor.jump_paragraphs(1)["text"])
        self.assertEqual("end", cursor.jump_paragraphs(1)["kind"])
        self.assertEqual("Parágrafo inicial.", cursor.jump_paragraphs(-1)["text"])

    def test_batch_saves_the_document_and_rejects_the_http_error_page(self):
        requests = [(self.origin("arquivo-inexistente.html"), "Erro"), (self.origin("inicio.html"), "Página")]
        with TemporaryDirectory() as folder:
            output = Path(folder)
            batch = BatchPages(None, None, None, lambda: nullcontext(self.browser), output / "Buscador.ini", output)
            saved, failed = batch.receive(requests, original=True, references=False)
            self.assertEqual((["Página.htm"], ["Erro"]), (saved, failed))
            self.assertFalse((output / "Erro.htm").exists())
            self.assertEqual((ROOT / "testes/paginas/inicio.html").read_bytes(), (output / "Página.htm").read_bytes())

    def test_reset_uses_browser_defaults_unless_the_page_cancels_the_event(self):
        self.browser.navigate(self.origin("dinamica.html"))
        items = self.browser.snapshot()["items"]
        form = next(item for item in items if item["kind"] == "form")
        reset = next(item for item in items if item.get("inputType") == "reset")
        name = next(item for item in items if item["htmlId"] == "nome")
        self.browser.edit(name, "Maria")
        self.browser.execute("document.querySelector('form').addEventListener('reset', e => e.preventDefault(), {once: true});")
        self.assertIsNone(self.browser.reset_form(reset))
        self.assertEqual("Maria", self.browser.execute("return document.querySelector('#nome').value;"))
        self.assertEqual(form["node"], self.browser.reset_form(reset))
        self.assertEqual("", self.browser.execute("return document.querySelector('#nome').value;"))

    def test_checkbox_in_frame_can_redirect_parent_to_results(self):
        session = ReadingSession(self.browser, lambda *_args, **_kwargs: None)
        session.open(self.origin("inicio.html"))
        frame_source = """
            <title>Verificação local</title>
            <label><input type="checkbox">Confirmar</label>
            <script>
                document.querySelector("input").addEventListener("change", event => {
                    if (event.isTrusted && event.target.checked) {
                        setTimeout(() => { parent.location.href = "/dinamica.html"; }, 150);
                    }
                });
            </script>
        """
        self.browser.execute(
            "const frame = document.createElement('iframe'); frame.title = 'Verificação simulada'; "
            "frame.srcdoc = arguments[0]; document.body.append(frame);", frame_source)
        session.refresh()
        frame = next(item for item in session.cursor.page["items"] if item["text"] == "Verificação simulada")
        self.browser.enter_frame(frame)
        session.refresh()
        self.assertEqual("Verificação local", session.cursor.current["text"])
        checkbox = session.cursor.move(1, {"toggle"})
        self.assertFalse(checkbox["checked"])
        self.browser.click(checkbox)
        deadline = monotonic() + 5
        while session.cursor.page["frames"] and monotonic() < deadline:
            sleep(0.05)
            session.refresh(observe_navigation=True)
        self.assertEqual((), session.cursor.page["frames"])
        self.assertEqual("Formulário dinâmico de teste", session.cursor.current["text"])

    def test_reading_keeps_the_chrome_window_minimized(self):
        with isolated_desktop(), Browser(visible=True, minimized=True) as browser:
            browser.navigate(self.origin("inicio.html"))
            before = browser.snapshot()
            window = browser.cdp("Browser.getWindowForTarget")
            if window["bounds"]["windowState"] != "minimized":
                browser.cdp("Browser.setWindowBounds", windowId=window["windowId"], bounds={"windowState": "minimized"})
            self.assertIsNone(browser.snapshot(since=before["version"]))
            after = browser.snapshot()
            state = browser.cdp("Browser.getWindowForTarget")["bounds"]["windowState"]
            self.assertEqual("minimized", state)
            self.assertEqual(before["document"], after["document"])

    def test_search_combobox_stays_editable_and_submits_query(self):
        self.browser.navigate(self.origin("semantica.html"))
        items = self.browser.snapshot()["items"]
        search = next(item for item in items if item["text"] == "Pesquisar")
        bio = next(item for item in items if item["text"] == "Biografia")
        send = next(item for item in items if item["text"] == "Enviar alternativa")
        self.assertTrue(search["inlineSearch"])
        self.assertFalse(bio["inlineSearch"])
        self.assertIn("Sem descrição", (item["text"] for item in items if item["kind"] == "link"))
        self.browser.edit(search, "Webvox e Dosvox")
        self.browser.execute("const cover = document.createElement('div'); "
                             "cover.style.cssText='position:fixed;inset:0;z-index:2147483647;background:#eee'; "
                             "document.body.append(cover);")
        self.browser.submit(send)
        deadline = monotonic() + 3
        address = self.browser.snapshot()["url"]
        while "?" not in address and monotonic() < deadline:
            sleep(0.02)
            address = self.browser.snapshot()["url"]
        self.assertIn("q=Webvox+e+Dosvox", address)

    def test_download_keeps_original_document_and_bytes(self):
        with TemporaryDirectory() as folder:
            inbox = ChromeDownloads(folder)
            with Browser(downloads=inbox) as browser:
                browser.navigate(self.origin("inicio.html"))
                old = browser.snapshot()
                browser.navigate(self.origin("anexo-teste"))
                after = browser.snapshot()
                self.assertTrue(after["download_started"])
                self.assertEqual(old["url"], after["url"])
                deadline = monotonic() + 6
                while inbox.ready.empty() and monotonic() < deadline:
                    sleep(0.05)
                    browser.snapshot()
                transfer = inbox.ready.get_nowait()
                self.assertEqual("relatorio.bin", transfer.name)
                self.assertEqual("application/x-webvox", transfer.mime)
                self.assertEqual(b"Arquivo original\x00\xff", transfer.path.read_bytes())
                with self.assertRaisesRegex(BrowserError, "mudou"):
                    browser.original_source(expected_url=self.origin("dinamica.html"))

    def test_link_activation_uses_keyboard_and_recovers_recreated_link(self):
        session = ReadingSession(self.browser, lambda *_args, **_kwargs: None)
        original_tab = self.browser.handle()
        session.open(self.origin("inicio.html"))
        link = session.cursor.move(1, CONTROLS)
        self.browser.execute("const link = [...document.links].find(a => a.href === arguments[0]); "
                             "link.replaceWith(link.cloneNode(true)); "
                             "const cover = document.createElement('div'); "
                             "cover.style.cssText='position:fixed;inset:0;z-index:2147483647;background:#eee'; "
                             "document.body.append(cover);", link["href"])
        self.assertFalse(self.browser.activate_link(link))
        session.refresh()
        self.assertEqual("Formulário dinâmico de teste", session.cursor.current["text"])
        tab_link = session.cursor.move(1, {"link"})
        self.assertTrue(self.browser.activate_link(tab_link))
        session.refresh()
        self.assertEqual("Página estática de teste", session.cursor.current["text"])
        self.browser.close_tab(original_tab)

    def test_cached_dom_snapshot_is_reused_until_document_changes(self):
        self.browser.navigate(self.origin("inicio.html"))
        first = self.browser.snapshot()
        self.assertIsNone(self.browser.snapshot(since=first["version"]))
        self.assertEqual(first["positions"]["link"], [first["controls"][0]])
        self.browser.execute("document.querySelector('p').append(' Trecho editado.');")
        updated = self.browser.snapshot(since=first["version"])
        self.assertNotEqual(first["version"], updated["version"])
        self.assertTrue(any("Trecho editado." in entry["text"] for entry in updated["items"]))
        self.assertIsNone(self.browser.snapshot(since=updated["version"]))

    def test_controlled_login_and_canceled_click(self):
        exercise_form(self.browser, self.origin("login.html"))

    def test_unavailable_login_button_releases_validation_listener(self):
        self.browser.navigate(self.origin("login.html"))
        login = next(i for i in self.browser.snapshot()["items"] if i.get("loginButton"))
        self.browser.execute("document.querySelector('#entrar').hidden = true")
        with self.assertRaises(BrowserError):
            self.browser.submit(login)
        self.assertTrue(self.browser.execute("return !window[Symbol.for('webvox.reader')].validation && !envios"))

    def test_secret_field_changes_before_typing_or_during_clear(self):
        self.browser.navigate(self.origin("confirmacao.html"))
        self.browser.execute("document.querySelector('#etapa').hidden = false")
        secret, code = [i for i in self.browser.snapshot()["items"] if i["kind"] == "edit"]
        self.browser.execute("document.querySelector('input[type=password]').type = 'text'")
        with self.assertRaisesRegex(BrowserError, "campo protegido"):
            self.browser.edit(secret, PASSWORD)
        self.browser.execute("""
            const code = document.querySelector('input[autocomplete]');
            code.oninput = () => { if (!code.value) code.removeAttribute('autocomplete'); };
        """)
        with self.assertRaisesRegex(BrowserError, "campo protegido"):
            self.browser.edit(code, CODE)
        self.assertTrue(self.browser.execute("return Array.from(document.querySelectorAll('input')).every(n => !n.value)"))

    def test_native_submit_preserves_required_field_and_javascript(self):
        session = ReadingSession(self.browser, lambda *_args, **_kwargs: None)
        session.open(self.origin("dinamica.html"))
        cursor = session.cursor
        button = self.by_id(cursor, "enviar")
        self.assertTrue(self.browser.submit(button))
        self.assertEqual("Aguardando edição.", self.browser.execute("return document.querySelector('#status').textContent"))
        self.browser.edit(self.by_id(cursor, "nome"), "Maria")
        self.assertIsNone(self.browser.submit(button))
        self.assertIn("Cadastro de Maria confirmado", self.browser.execute("return document.querySelector('#status').textContent"))
        self.browser.execute("document.querySelector('#nome').type = 'date'; document.querySelector('#nome').value = ''")
        session.refresh()
        date = self.by_id(cursor, "nome")
        with self.assertRaisesRegex(BrowserError, "formato"):
            self.browser.edit(date, "31-12-2026")
        self.browser.edit(date, "2026-12-31")
        self.assertEqual("2026-12-31", self.browser.execute("return document.querySelector('#nome').value"))

    def test_rich_text_and_legitimate_neighbor_are_independent(self):
        self.browser.navigate(self.origin("editores.html"))
        def fields():
            return [e for e in self.browser.snapshot()["items"] if e["kind"] == "edit"]
        self.assertEqual(["Mensagem", "Notas", "Rascunho"], [e["text"] for e in fields()])
        for value in ("Primeira\nSegunda\n\nOutra", "Edição 😀\nFim", ""):
            self.browser.edit(fields()[0], value)
            self.assertEqual([value, "Uma\n\nOutra", ""], [e["value"] for e in fields()])
            self.assertEqual([not value, 0], self.browser.execute("return [document.querySelector('#send').disabled, presses]"))

    def test_empty_editable_blocks_retain_blank_lines_without_paragraph_wrappers(self):
        self.browser.navigate(self.origin("editores.html"))
        def field():
            fields = [entry for entry in self.browser.snapshot()["items"] if entry["kind"] == "edit"]
            self.assertEqual(len(fields), 1)
            return fields[0]

        for mode in ("true", "plaintext-only"):
            for value in ("Um\nDois\n\nFim", "Linha\n", "\nInicio", "Fim\n\n\n", "\n"):
                with self.subTest(mode=mode, value=value):
                    self.browser.execute(
                        "document.body.innerHTML='<div contenteditable=' + arguments[0] + '></div>'", mode)
                    self.browser.edit(field(), value)
                    self.assertEqual(value, field()["value"])

    def test_editor_limits_and_form_shortcuts(self):
        session = ReadingSession(self.browser, lambda *_args, **_kwargs: None)
        session.open(self.origin("inicio.html"))
        self.browser.execute("""
          document.body.innerHTML = '<form><textarea name=q role=combobox maxlength=2048></textarea>'
              + '<input maxlength=0><button>Salvar</button></form><div role=form aria-label=Outro>'
              + '<textarea aria-multiline=true role=combobox></textarea><input></div>';
        """)
        session.refresh()
        cursor = session.cursor
        first = cursor.move(1, {"form"})
        search = cursor.move(1, {"edit"})
        self.assertTrue(search["inlineSearch"])
        self.assertEqual(2048, search["maxLength"])
        self.assertEqual(0, cursor.move(1, {"edit"})["maxLength"])
        self.assertEqual("Outro", cursor.move(1, {"form"})["text"])
        area = cursor.move(1, {"edit"})
        self.assertFalse(area["inlineSearch"])
        value = ("longa " * 1000) + "😀"
        self.browser.edit(area, value + "\nlinha")
        field = cursor.move(1, {"edit"})
        self.assertIsNone(field["maxLength"])
        self.browser.edit(field, value)
        session.refresh()
        self.assertEqual(value, cursor.current["value"])
        self.assertEqual(value + "\nlinha", cursor.move(-1, {"edit"})["value"])
        cursor.move(-1, {"form"})
        self.assertEqual(first["id"], cursor.move(-1, {"form"})["id"])

    def test_form_and_dynamic_cursor(self):
        session = ReadingSession(self.browser, lambda *_args, **_kwargs: None)
        session.open(self.origin("dinamica.html"))
        cursor = session.cursor
        field = self.by_id(cursor, "nome")
        self.browser.edit(field, "Márcia")
        self.assertEqual("Márcia", self.browser.execute("return document.querySelector('#nome').value"))
        self.browser.edit(field, "João")
        self.assertEqual("João", self.browser.execute("return document.querySelector('#nome').value"))
        self.browser.edit(field, "")
        self.assertEqual("", self.browser.execute("return document.querySelector('#nome').value"))
        self.browser.edit(field, "João")
        password = self.by_id(cursor, "sigilo")
        self.browser.edit(password, "segredo")
        session.refresh()
        self.assertEqual("", self.by_id(cursor, "sigilo")["value"])
        self.assertNotIn("segredo", str(cursor.page))
        checkbox = self.by_id(cursor, "aviso")
        self.browser.execute(
            "window.marks = []; document.querySelector('#aviso').addEventListener('change', "
            "event => window.marks.push([event.target.checked, event.isTrusted]));"
        )
        for checked in (True, True, False, True):
            self.browser.set_toggle(checkbox, checked)
        self.assertEqual([[True, True], [False, True], [True, True]], self.browser.execute("return window.marks"))
        pick = self.by_id(cursor, "categoria")
        self.browser.select(pick["choices"][1])
        self.assertEqual([True, "Segunda"], self.browser.execute(
            "return [document.querySelector('#aviso').checked, document.querySelector('#categoria').value]"
        ))
        self.browser.click(self.by_id(cursor, "enviar"))
        session.refresh()
        self.assertIn("Cadastro de João confirmado pelo JavaScript.",
                      [item["text"] for item in cursor.page["items"]])
        cursor.index = cursor.page["items"].index(self.by_id(cursor, "inserir"))
        old_index = cursor.index
        self.browser.click(cursor.current)
        session.refresh()
        self.assertGreater(cursor.index, old_index)
        self.assertEqual("inserir", cursor.current["htmlId"])
        cursor.move(1, {"button"})
        old_id = cursor.current["id"]
        self.browser.click(cursor.current)
        session.refresh()
        self.assertEqual("recriar", cursor.current["htmlId"])
        self.assertNotEqual(old_id, cursor.current["id"])
        cursor.move(1, {"link"})
        before = session.save()
        self.assertTrue(self.browser.click(cursor.current))
        session.refresh_after_action(before)
        self.assertTrue(session.back())
        self.assertIn("nova aba", cursor.current["text"])

    def test_stale_element_and_driver_error(self):
        session = ReadingSession(self.browser, lambda *_args, **_kwargs: None)
        session.open(self.origin("dinamica.html"))
        button = self.by_id(session.cursor, "recriar")
        self.browser.execute("document.querySelector('#recriar').remove();")
        with self.assertRaisesRegex(BrowserError, "O elemento mudou"):
            self.browser.click(button)
        previous_field = self.by_id(session.cursor, "nome")
        session.open(self.origin("semantica.html"))
        with self.assertRaisesRegex(BrowserError, "O elemento mudou"):
            self.browser.edit(previous_field, "Não editar outra página")
        with self.assertRaisesRegex(BrowserError, "Falha controlada"):
            self.browser.execute("throw new Error('Falha controlada');")
        with self.assertRaisesRegex(BrowserError, "inválido"):
            self.browser.navigate("http://[")

    def test_frame_navigation_and_history(self):
        session = ReadingSession(self.browser, lambda *_args, **_kwargs: None)
        session.open(self.origin("quadros.html"))
        cursor = session.cursor
        self.assertEqual("frameset", cursor.move(1)["kind"])
        frame = cursor.move(1, {"frame"})
        before = session.save()
        self.browser.enter_frame(frame)
        session.refresh_after_action(before)
        self.assertEqual("Interior do quadro", cursor.current["text"])
        self.assertEqual((ROOT / "testes/paginas/quadro-conteudo.html").read_bytes(), self.browser.original_source())
        cursor.move(1)
        session.reload()
        self.assertEqual("Primeiro parágrafo do quadro.", cursor.current["text"])

        link = cursor.move(1, {"link"})
        before = session.save()
        self.browser.click(link)
        session.refresh_after_action(before)
        self.assertEqual("Formulário dinâmico de teste", cursor.current["text"])
        self.assertTrue(session.back())
        self.assertEqual("Formulário neste quadro", cursor.current["text"])

        frame = cursor.move(1, {"frame"})
        before = session.save()
        self.browser.enter_frame(frame)
        session.refresh_after_action(before)
        self.assertEqual("Interior aninhado", cursor.current["text"])
        self.assertIn(b"<p>Texto aninhado.</p>", self.browser.original_source())
        self.assertEqual("Texto aninhado.", cursor.move(1)["text"])
        self.assertTrue(session.back())
        self.assertEqual("Quadro interno", cursor.current["text"])

        link = cursor.move(-1, {"link"})
        before = session.save()
        self.assertTrue(self.browser.click(link))
        session.refresh_after_action(before)
        self.assertEqual("Página estática de teste", cursor.current["text"])
        self.assertTrue(session.back())
        self.assertEqual("Abrir aba do quadro", cursor.current["text"])
        self.assertTrue(session.back())
        self.assertEqual("Conteúdo incorporado", cursor.current["text"])
        self.assertFalse(session.back())

    def test_removed_frame_recovers_parent(self):
        session = ReadingSession(self.browser, lambda *_args, **_kwargs: None)
        session.open(self.origin("quadros.html"))
        frame = session.cursor.move(1, {"frame"})
        before = session.save()
        self.browser.enter_frame(frame)
        session.refresh_after_action(before)
        self.browser.execute("setTimeout(() => window.frameElement.remove(), 0)")
        deadline = monotonic() + 3
        while session.cursor.page["frames"] and monotonic() < deadline:
            session.refresh(observe_navigation=True)
            sleep(0.025)
        self.assertEqual((), session.cursor.page["frames"])
        self.assertEqual("Página estática incorporada", session.cursor.current["text"])
        self.assertFalse(session.back())

    def test_bookmark_fragments_and_dynamic_hash(self):
        session = ReadingSession(self.browser, lambda *_args, **_kwargs: None)
        session.open(self.origin("inicio.html"))
        cursor = session.cursor
        self.browser.execute('''
            document.querySelector('main').insertAdjacentHTML('beforeend',
                '<a name="seção"></a><p>Destino nomeado</p><div id="região"><p>Destino em bloco</p></div>');
            location.hash = 'seção';
        ''')
        session.refresh(observe_navigation=True)
        self.assertEqual("Destino nomeado", cursor.current["text"])
        self.browser.execute("location.hash = 'região';")
        session.refresh(observe_navigation=True)
        self.assertEqual("Destino em bloco", cursor.current["text"])
        self.browser.execute("history.replaceState({}, '', '#estado-do-site');")
        session.refresh(observe_navigation=True)
        self.assertEqual("Destino em bloco", cursor.current["text"])
        self.assertEqual(2, len(session.history))
        self.assertTrue(session.back())
        self.assertEqual("Destino nomeado", cursor.current["text"])

    def test_upload_uses_the_native_file_control(self):
        session = ReadingSession(self.browser, lambda *_args, **_kwargs: None)
        session.open(self.origin("semantica.html"))
        field = next(item for item in session.cursor.page["items"] if item.get("inputType") == "file")
        self.browser.edit(field, str(ROOT / "testes/paginas/inicio.html"))
        self.assertEqual("inicio.html", self.browser.execute("return document.querySelector('[type=file]').files[0].name"))
        session.refresh()
        self.assertNotIn("inicio.html", str(session.cursor.page))

    def test_original_source_is_captured_before_javascript_changes(self):
        session = ReadingSession(self.browser, lambda *_args, **_kwargs: None)
        session.open(self.origin("dinamica.html"))
        self.browser.execute("document.querySelector('#status').textContent = 'Texto gerado pelo teste';")
        session.refresh()
        self.assertIn("Texto gerado pelo teste", str(session.cursor.page))
        original = self.browser.original_source()
        self.assertEqual((ROOT / "testes/paginas/dinamica.html").read_bytes(), original)

    def test_original_source_selects_the_correct_frame_and_document(self):
        browser = self.browser
        with search_provider() as server:
            address = f"http://127.0.0.1:{server.server_port}/fontes-quadros"
            browser.navigate(address)
            frames = [item for item in browser.snapshot()["items"] if item["kind"] == "frame"]
            contents = []
            for frame in frames[:2]:
                browser.enter_frame(frame)
                page = browser.snapshot()
                label = page["items"][0]["text"]
                self.assertTrue(label.endswith(" alterada"))
                reference = label.split()[-2]
                source = browser.original_source(expected_url=page["url"])
                self.assertEqual(server.frame_sources["/quadro-fonte.html", reference], source)
                contents.append(source)
                nested = next(item for item in page["items"] if item["kind"] == "frame")
                browser.enter_frame(nested)
                browser.snapshot()
                self.assertEqual(server.frame_sources["/fonte-interna.html", reference], browser.original_source())
                browser.focus_frames(())
            self.assertNotEqual(*contents)
            self.assertEqual(2, sum(path == "/quadro-fonte.html" for path, _ in server.frame_sources))
            self.assertEqual(2, sum(path == "/fonte-interna.html" for path, _ in server.frame_sources))

            browser.enter_frame(frames[2])
            self.assertEqual(EMBEDDED_SOURCE.encode("utf-8"), browser.original_source())
            browser.navigate(address)
            frame = next(item for item in browser.snapshot()["items"] if item["kind"] == "frame")
            browser.enter_frame(frame)
            page = browser.snapshot()
            new_reference = page["items"][0]["text"].split()[-2]
            updated = browser.original_source(expected_url=page["url"])
            self.assertNotIn(updated, contents)
            self.assertEqual(server.frame_sources["/quadro-fonte.html", new_reference], updated)

    @staticmethod
    def by_id(cursor, dom_id):
        return next(item for item in cursor.page["items"] if item["htmlId"] == dom_id)

    @classmethod
    def origin(cls, path):
        return f"http://127.0.0.1:{cls.server.server_port}/{path}"


if __name__ == "__main__":
    unittest.main(verbosity=2)
