"""Valida o executável portátil ou a cópia instalada em uma pasta de teste."""

import argparse
from base64 import b64encode
from contextlib import contextmanager, nullcontext
from email import policy
from email.parser import BytesParser
from functools import partial
import gzip
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from itertools import count
import json
import os
from pathlib import Path
from shutil import which
import subprocess
from statistics import mean
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
from urllib.parse import parse_qs, urlsplit
import wave
import winreg

from dados_login import CODE, PASSWORD, PREVIOUS_CODE, USER as LOGIN_USER
from desktop_gui import DesktopProcess, direct_children, isolated_desktop
from empacotar import pe_i386
from validar_teclado import Trace, check_spoken_repetition, exercise_field_navigation, exercise_repeat, expect_field_line
from windows_gui import USER, go_to_page_start, press, type_text, wait_for, windows


ROOT = Path(__file__).resolve().parents[1]
SILENT = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
WEBVIEW_ATTACHMENT = b"Original do WebView2\x00\xff" * 1024
WEBVIEW_SOURCE = """<!doctype html><meta charset="windows-1252"><title>Fonte original</title>
<p id="trecho">Texto original com acentuação.</p>
<script>document.querySelector('#trecho').textContent = 'Texto alterado pelo JavaScript.';</script>
""".encode("cp1252")
EMBEDDED_SOURCE = "<!doctype html><title>Quadro em linha</title><p>Descrição preservada.</p>"


@contextmanager
def install(installer, target):
    registry = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\WebvoxModerno_is1"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry):
            raise RuntimeError("Já existe uma instalação do Webvox neste perfil. Use o teste portátil.")
    except FileNotFoundError:
        pass
    subprocess.run([installer, "/SP-", *SILENT, "/NOICONS", f"/DIR={target}"], check=True, timeout=120)
    try:
        yield target
    finally:
        subprocess.run([target / "unins000.exe", *SILENT], check=True, timeout=90)


@contextmanager
def search_provider():
    class Handler(BaseHTTPRequestHandler):
        def handle(self):
            try:
                super().handle()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                # O navegador pode fechar a conexão ao cancelar o carregamento.
                return

        def do_GET(self):
            parts = urlsplit(self.path)
            cookie = None
            content_type = "text/html; charset=utf-8"
            if parts.path == "/tom-de-teste.wav":
                output = BytesIO()
                with wave.open(output, "wb") as wav:
                    wav.setparams((1, 1, 8000, 0, "NONE", ""))
                    wav.writeframes(b"\x80" * (8000 * 30))
                data = output.getvalue()
                requested = self.headers.get("Range")
                if requested:
                    first, _, last = requested.removeprefix("bytes=").partition("-")
                    start = int(first)
                    end = min(int(last), len(data) - 1) if last else len(data) - 1
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
                    data = data[start:end + 1]
                else:
                    self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if parts.path in {"/midia", "/midia-quadro"}:
                title = "Mídia da página" if parts.path == "/midia" else "Mídia do quadro"
                frame = (f'<iframe title="Player no quadro" src="http://localhost:{self.server.server_port}/midia-quadro"></iframe>'
                         if parts.path == "/midia" else "")
                response = (f'<!doctype html><meta charset="utf-8"><title>{title}</title>'
                            '<video src="/tom-de-teste.wav" preload="auto" controls></video>'
                            '<script>document.querySelector("video").volume = 0.5;</script>'
                            f'<p>Texto depois do vídeo.</p>{frame}').encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(response)
                return
            if parts.path == "/anexo":
                self.send_response(200)
                self.send_header("Content-Type", "application/x-webvox-teste")
                self.send_header("Content-Disposition", "attachment; filename=original.bin")
                self.end_headers()
                self.wfile.write(b"Original do Chrome\x00\xff")
                return
            elif parts.path in {"/anexo-lento", "/anexo-descartar"}:
                delayed = parts.path == "/anexo-lento"
                name = "arquivo-webview2.bin" if delayed else "descartar.bin"
                self.send_response(200)
                self.send_header("Content-Type", "application/x-webvox-teste")
                self.send_header("Content-Disposition", f"attachment; filename={name}")
                self.send_header("Content-Length", str(len(WEBVIEW_ATTACHMENT)))
                self.end_headers()
                midpoint = len(WEBVIEW_ATTACHMENT) // 2
                self.wfile.write(WEBVIEW_ATTACHMENT[:midpoint])
                self.wfile.flush()
                if delayed:
                    self.server.attachment_loading.set()
                    self.server.attachment_release.wait(15)
                self.wfile.write(WEBVIEW_ATTACHMENT[midpoint:])
                return
            elif parts.path == "/anexos-webview2":
                response = """<!doctype html><title>Índice local de anexos</title>
                <a href="/anexo-lento">Receber anexo lento</a>
                <a href="/busca">Próximo elo do índice</a>"""
            elif parts.path == "/origem-fonte-webview2":
                self.send_response(302)
                self.send_header("Location", "/fonte-webview2.html")
                self.end_headers()
                return
            elif parts.path == "/idioma-redirecionado":
                self.send_response(302)
                self.send_header("Location", "/idioma-principal")
                self.end_headers()
                return
            elif parts.path in {"/idioma-principal", "/idioma-quadro", "/idioma-nova-aba"}:
                language = self.headers.get("Accept-Language", "")
                response = f"<title>{escape(language)}</title>"
                if parts.path == "/idioma-principal":
                    frame = f"http://localhost:{self.server.server_port}/idioma-quadro"
                    response += (f'<iframe src="{frame}" title="Quadro de idioma"></iframe>'
                                 '<a target="_blank" href="/idioma-nova-aba">Elo em outra aba</a>')
            elif parts.path == "/fonte-webview2.html":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=windows-1252")
                self.send_header("Content-Encoding", "gzip")
                self.end_headers()
                self.wfile.write(gzip.compress(WEBVIEW_SOURCE))
                return
            elif parts.path == "/avisos-http":
                response = """<!doctype html><title>Índice de avisos HTTP</title>
                <a href="/erro-http/403">Abrir acesso recusado</a>
                <a href="/erro-http/404">Abrir endereço ausente</a>"""
            elif parts.path == "/atalhos-de-elo":
                response = """<!doctype html><title>Índice de atalhos de elo</title>
                <a hidden href="/ausente" accesskey="a">Elo oculto</a>
                <a aria-disabled="true" href="/ausente" accesskey="a">Elo indisponível</a>
                <a href="/busca" accesskey="A x">Destino do atalho</a>
                <a href="/ausente" accesskey="a">Atalho duplicado</a>
                <div id="grupo">
                    <button type="button" onclick="reordenar()">Reordenar botões</button>
                    <button type="button">Outro botão</button>
                </div>
                <script>
                    function reordenar() {
                        const group = document.getElementById('grupo');
                        group.replaceChildren(...[...group.children].reverse().map(node => node.cloneNode(true)));
                    }
                </script>"""
            elif parts.path == "/indice-autenticacao":
                response = """<title>Índice de autenticação</title>
                <a href="/auth/cancelar">Abrir e cancelar</a>
                <a href="/auth/entrar">Abrir página protegida</a>"""
            elif parts.path in {"/auth/cancelar", "/auth/entrar"}:
                authorized = "Basic " + b64encode(b"conta-de-teste:senha-de-teste").decode("ascii")
                received = self.headers.get("Authorization")
                self.server.authentication_attempts.append((parts.path, received))
                if received != authorized:
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", 'Basic realm="' + parts.path + '"')
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(b"<title>Credenciais ausentes</title>")
                    return
                response = "<title>Conta autenticada</title><p>Página protegida recebida.</p>"
            elif parts.path in {"/erro-http/403", "/erro-http/404"}:
                status = int(parts.path.rsplit("/", 1)[-1])
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(f"<title>Erro HTTP {status} de teste</title><p>Resposta do servidor.</p>".encode())
                return
            elif parts.path == "/fontes-quadros":
                address = f"http://localhost:{self.server.server_port}/quadro-fonte.html"
                response = f"""<!doctype html><title>Fontes de quadros</title>
                <iframe title="Primeiro quadro de fonte" src="{address}"></iframe>
                <iframe title="Segundo quadro de fonte" src="{address}"></iframe>
                <iframe title="Quadro em linha" srcdoc="{escape(EMBEDDED_SOURCE, quote=True)}"></iframe>"""
            elif parts.path == "/fontes-quadros-rotativos":
                response = """<!doctype html><title>Fontes de quadros rotativos</title>
                <iframe src="/fonte-rotativa?numero=primeira"></iframe>
                <iframe src="/fonte-grande.html"></iframe>
                <iframe id="rotativo" src="/fonte-rotativa?numero=inicial"></iframe>"""
            elif parts.path == "/fonte-rotativa":
                number = parse_qs(parts.query).get("numero", [""])[0]
                response = f"<!doctype html><title>Fonte {escape(number)}</title>"
            elif parts.path == "/fonte-grande.html":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(b"<!doctype html><title>Fonte HTTP acima do limite</title><!--")
                block = b"a" * (1024 * 1024)
                for _ in range(16):
                    self.wfile.write(block)
                self.wfile.write(b"-->")
                return
            elif parts.path == "/recurso-nao-documento":
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("X-Webvox-Teste", "Document")
                self.end_headers()
                self.wfile.write(b"Recurso auxiliar")
                return
            elif parts.path in {"/quadro-fonte.html", "/fonte-interna.html"}:
                outer = parts.path == "/quadro-fonte.html"
                ref = str(next(self.server.frame_source_ids)) if outer else parse_qs(parts.query)["ref"][0]
                name = "Fonte original" if outer else "Fonte interna"
                inner = f'<iframe title="Quadro interno de fonte" src="/fonte-interna.html?ref={ref}"></iframe>' if outer else ""
                source = (f'<meta charset="windows-1252"><title>{name} {ref}</title><p>Descrição {ref}.</p>'
                          f'{inner}<script>document.title += " alterada"</script>').encode("cp1252")
                self.server.frame_sources[parts.path, ref] = source
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=windows-1252")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Encoding", "gzip")
                self.end_headers()
                self.wfile.write(gzip.compress(source))
                return
            elif parts.path == "/enviar-webview2":
                self.server.upload_methods.append("GET")
                response = """<!doctype html><title>Envio de arquivo no WebView2</title>
                <form method="post" enctype="multipart/form-data">
                  <label for="arquivo">Arquivo do ensaio</label>
                  <input id="arquivo" name="documento" type="file" required
                    onchange="this.form.elements.evento.value = event.isTrusted ? 'nativo' : 'sintético'">
                  <input type="hidden" name="evento">
                  <input type="hidden" name="quadro">
                  <button type="submit">Enviar documento</button>
                </form><script>
                const indices = [];
                for (let frame = window; frame !== top; frame = frame.parent) {
                  for (let i = 0; i < frame.parent.length; ++i)
                    if (frame.parent[i] === frame) indices.unshift(i);
                }
                document.forms[0].elements.quadro.value = indices.join('.');
                </script>"""
            elif parts.path == "/envio-em-quadro":
                address = f"http://localhost:{self.server.server_port}/quadro-do-envio"
                response = f"""<!doctype html><title>Quadros para enviar arquivo</title>
                <iframe title="Primeiro quadro de envio" src="{address}"></iframe>
                <iframe title="Segundo quadro de envio" src="{address}"></iframe>"""
            elif parts.path == "/quadro-do-envio":
                response = """<!doctype html><title>Página de envio incorporada</title>
                <iframe title="Formulário incorporado" src="/enviar-webview2"></iframe>"""
            elif parts.path == "/lenta":
                self.server.loading.set()
                self.server.release.wait(12)
                response = "<title>Página lenta recebida</title><p>Conteúdo depois da espera.</p>"
            elif parts.path == "/busca":
                self.server.query = parse_qs(parts.query).get("q")
                response = "<title>Resultado de busca do ensaio</title><p>Termo recebido no servidor local.</p>"
            elif parts.path == "/elos":
                if parts.query in {"retomada", "dialogo"}:
                    self.server.visits += 1
                    if self.server.visits == 2 and parts.query == "retomada":
                        self.server.loading.set()
                        self.server.release.wait(12)
                response = "<title>Índice de notícias de teste</title>" + "".join(
                    f'<p><a href="/busca?q={index}">Notícia {index}</a></p>' for index in range(1, 65))
                if parts.query == "dialogo" and self.server.visits == 2:
                    response += "<script>if (!confirm('Retomar a leitura?')) document.body.replaceChildren();</script>"
                if parts.query == "janela":
                    response += """<script>
                    let last;
                    function checkWindow() {
                        const status = document.visibilityState + '-' + document.hasFocus();
                        if (last !== status) {
                            last = status;
                            fetch('/estado-janela?' + status, {cache:'no-store'});
                        }
                        requestAnimationFrame(checkWindow);
                    }
                    requestAnimationFrame(checkWindow);
                    </script>"""
            elif parts.path == "/estado-janela":
                self.server.window_states.append(parts.query)
                response = "ok"
            elif parts.path == "/renderizacao":
                self.server.visits += 1
                response = """<!doctype html><title>Índice dinâmico</title>
                <main hidden></main><script>
                const main = document.querySelector('main');
                for (let i = 1; i <= 80; i++) {
                    const a = document.createElement('a');
                    a.href = '/busca?q=' + i;
                    a.textContent = 'Notícia ' + i;
                    main.appendChild(document.createElement('p')).appendChild(a);
                }
                requestAnimationFrame(async () => {
                    if (document.hidden || document.hasFocus()) return;
                    main.hidden = false;
                    if (await (await fetch('/atrasar-script')).text() === 'sim') {
                        await fetch('/script-ocupado');
                        const end = performance.now() + (location.search === '?breve' ? 2350 : 12000);
                        while (performance.now() < end) {}
                        main.appendChild(document.createElement('p')).textContent = 'O script terminou.';
                    }
                });
                </script>"""
            elif parts.path == "/atrasar-script":
                self.server.loading.set()
                response = "sim" if self.server.visits == 1 and self.server.release.wait(12) else "não"
            elif parts.path == "/script-ocupado":
                self.server.link_loading.set()
                response = "ok"
            elif parts.path == "/elo-ocupado":
                self.server.visits += 1
                response = """<!doctype html><title>Elo com script lento</title>
                <a href="/busca?q=primeiro">Elo inicial</a><a href="/busca?q=seguinte">Elo seguinte</a>
                <script>
                document.links[0].onclick = event => {
                    fetch('/script-ocupado');
                    const end = performance.now() + 12000;
                    while (performance.now() < end) {}
                };
                </script>"""
            elif parts.path == "/login-controlado":
                response = (ROOT / "testes/paginas/login.html").read_text(encoding="utf-8")
            elif parts.path == "/confirmacao-dinamica":
                response = (ROOT / "testes/paginas/confirmacao.html").read_text(encoding="utf-8")
                response = response.replace("{{anterior}}", PREVIOUS_CODE).replace("{{codigo}}", CODE)
            elif parts.path == "/aguarde-local":
                response = """<title>Verificação de segurança</title><p>Aguarde a confirmação.</p>
                <script>setTimeout(() => location.replace('/codigo-local'), 1200)</script>"""
            elif parts.path == "/codigo-local":
                response = """<title>Confirmação de teste</title><form method="post">
                <input name="codigo" autocomplete="one-time-code" aria-label="Código de teste" maxlength="6" required>
                <button>Confirmar</button></form>"""
            elif parts.path == "/sessao-local":
                if "acesso=confirmado" not in self.headers.get("Cookie", ""):
                    self.send_error(403)
                    return
                response = "<title>Sessão confirmada</title><p>Acesso autorizado.</p>"
            elif parts.path == "/campos-ocupados":
                response = """<!doctype html><title>Campos em sequência</title>
                <input aria-label="Nome" id="nome"><input type="password" aria-label="Senha" id="senha">
                <p>Ainda sem alterações</p>
                <script>
                document.querySelector('#nome').addEventListener('input', () => {
                    const end = performance.now() + 1000;
                    while (performance.now() < end) {}
                    if (location.search === '?remover') {
                        document.querySelector('#senha').remove();
                        document.querySelector('p').textContent = 'O site removeu o campo de senha.';
                    }
                });
                document.querySelector('#senha').addEventListener('change', event => {
                    const correct = document.querySelector('#nome').value === 'Ana' && event.target.value === '9xy4z';
                    document.querySelector('p').textContent = correct ? 'Dois campos corretos' : 'Campo incorreto';
                });
                </script>"""
            elif parts.path == "/mapa-grande":
                response = """<!doctype html><title>Índice grande</title><main></main>
                <script>
                const main = document.querySelector('main');
                const contents = [];
                for (let i = 1; i <= 4000; i++)
                    contents.push('<p><a href="/busca?q=' + i + '">Notícia ' + i + '</a></p>');
                main.innerHTML = contents.join('');
                if (location.search === '?recriar') {
                    setInterval(() => main.innerHTML = contents.join(''), 300);
                } else setInterval(() => {
                    const now = performance.now();
                    main.firstElementChild.firstChild.href = '/busca?q=início' + now;
                    main.children[2000].firstChild.textContent = 'Meio ' + now;
                    main.lastElementChild.firstChild.textContent = 'Versão ' + now;
                }, 100);
                </script>"""
            elif parts.path == "/perfis-de-leitura":
                response = """<title>Página de ensaio dos perfis</title><a href="/lenta">Elo de ensaio</a>
                <form aria-label="Cadastro de ensaio"><label for="nome">Nome</label><input id="nome" type="text">
                <label><input type="checkbox" checked>Receber notícias</label>
                <button type="submit">Enviar cadastro</button></form>"""
            elif parts.path == "/marcas":
                response = """<title>Marcas de ensaio</title><form action="/marcas-recebidas">
                <label><input type="checkbox" name="avisos" value="sim">Receber avisos</label>
                <label><input type="radio" name="turno" value="manha" checked>Manhã</label>
                <label><input type="radio" name="turno" value="tarde">Tarde</label>
                <input type="hidden" name="alteracoes" value="">
                <button type="submit">Enviar marcas</button></form>
                <script>
                  document.forms[0].addEventListener("change", event => {
                    event.currentTarget.elements.alteracoes.value += event.target.value + " ";
                  });
                </script>"""
            elif parts.path == "/marcas-recebidas":
                self.server.marks_received = parse_qs(parts.query)
                response = "<title>Marcas recebidas</title>"
            elif parts.path == "/bipe-de-elos":
                response = """<meta charset="utf-8"><title>Sinal de localização por elos</title><p>Texto introdutório.</p>
                <p><a href="/busca">Elo comum</a></p>
                <h2>Seção com <span role="link" tabindex="0">Elo ARIA de título</span></h2>
                <img alt="Mapa de teste" usemap="#teste" width="20" height="20">
                <map name="teste"><area href="/busca" shape="rect" coords="0,0,20,20" alt="Área do mapa"></map>"""
            elif parts.path == "/formatos-de-som":
                response = "<title>Formatos de áudio</title>" + "".join(
                    f'<p><b><a href="/busca">Destaque {i}</a></b></p>'
                    f'<p><a href="/busca">Notícia {i}</a></p><hr>' for i in range(1, 34))
            elif parts.path == "/editar-area":
                response = """<title>Editor de área de texto</title>
                <form action="/area-recebida">
                  <label for="area">Texto do pedido</label>
                  <textarea id="area" name="texto" onchange="this.form.elements.alterada.value = 'sim'">Primeira linha
Remover linha
Última linha  </textarea>
                  <input type="hidden" name="alterada" value="não">
                  <button type="submit">Enviar texto</button>
                </form>"""
            elif parts.path == "/area-recebida":
                self.server.textarea_received = parse_qs(parts.query, keep_blank_values=True)
                response = "<title>Área de texto recebida</title>"
            elif parts.path == "/leitura-com-liane":
                response = """<!doctype html><title>Título para testar a voz Liane</title>
                <p>Primeiro parágrafo da leitura contínua. O teste precisa interromper este trecho enquanto ele ainda
                está sendo anunciado para verificar se o cursor para na linha selecionada, sem adiantar a leitura.</p>
                <p>Segundo parágrafo da leitura contínua.</p>"""
            elif parts.path == "/sintese-liane":
                phrase = "Síntese a descartar se uma tecla for recebida antes de terminar o processamento da frase. "
                response = ("<!doctype html><title>Ensaio de síntese</title><p>" + phrase * 120
                            + "</p><p>Trecho depois da síntese cancelada.</p>")
            elif parts.path == "/liane-continuada":
                response = ("<!doctype html><title>Leitura em partes</title><p>"
                            + "O banco do parque ficava atrás de uma árvore. " * 8
                            + "Até o fim.</p><p>Parágrafo seguinte da leitura.</p>")
            elif parts.path == "/liane-setas":
                response = "<title>Teste de setas com a Liane</title>" + "".join(
                    f"<p>Linha de leitura número {number}.</p>" for number in range(1, 74))
            elif parts.path == "/elos-lentos":
                target = f"/elo-lento?{parts.query}" if parts.query in {"documento", "secundario"} else "/elo-lento"
                response = f'<title>Índice de elos lentos</title><a href="{target}">Abrir elo lento</a><p>Item antigo.</p>'
            elif parts.path == "/elo-lento":
                if parts.query == "documento":
                    self.server.link_loading.set()
                    self.server.link_release.wait(12)
                timing = "async" if parts.query == "secundario" else "defer"
                response = f'''<!doctype html><title>Chegada do elo lento</title>
                <script {timing} src="/elo-recurso-lento.js"></script>
                <a href="#destino">Elo disponível para leitura</a>
                <p id="destino">Trecho antes do recurso.</p>'''
            elif parts.path == "/elo-recurso-lento.js":
                self.server.link_loading.set()
                self.server.link_release.wait(12)
                content_type = "text/javascript; charset=utf-8"
                response = "document.querySelector('#destino').textContent = 'Trecho atualizado pelo recurso.';"
            elif parts.path == "/sessao-iniciar":
                cookie = "webvox_teste=presente; Max-Age=3600; Path=/; HttpOnly; SameSite=Lax"
                response = "<title>Sessão local criada</title>"
            elif parts.path == "/sessao-consultar":
                present = "webvox_teste=presente" in self.headers.get("Cookie", "")
                response = "<title>Sessão local conservada</title>" if present else "<title>Sessão local ausente</title>"
            elif parts.path == "/dialogos":
                response = """<!doctype html><title>Diálogos na página local</title>
                <button type="button" onclick="document.querySelector('output').textContent =
                    confirm('Confirma a escolha no navegador?') ? 'Escolha confirmada' : 'Escolha cancelada'">
                    Abrir confirmação</button>
                <p><output>Nenhuma resposta ainda</output></p>
                <a href="/dialogo-carregamento">Abrir página com aviso</a>"""
            elif parts.path == "/dialogo-carregamento":
                response = """<!doctype html><title>Página local com aviso</title>
                <script>alert('Aviso durante a abertura.');</script>
                <p>Conteúdo liberado depois da resposta.</p>
                <a href="/dialogos">Voltar ao índice local</a>"""
            elif parts.path == "/quadros":
                address = f"http://localhost:{self.server.server_port}/quadro"
                response = f"""<!doctype html><title>Página local de quadros</title>
                <iframe title="Quadro de comparação" src="{address}"></iframe>
                <iframe id="escolhido" title="Quadro de outra origem" src="{address}"></iframe>
                <script>
                addEventListener('message', event => {{
                    const frame = document.getElementById('escolhido');
                    if (frame && frame.contentWindow === event.source && event.data === 'remover')
                        frame.remove();
                }});
                </script><p>Trecho do documento principal.</p>"""
            elif parts.path == "/quadro":
                response = """<!doctype html><title>Conteúdo do quadro</title>
                <script>
                    for (let i = 0; i < parent.length; i++)
                        if (parent[i] === window) document.title = 'Conteúdo do quadro ' + (i + 1);
                </script>
                <iframe title="Quadro interno" src="/quadro-interno"></iframe>
                <button type="button" onclick="parent.postMessage('remover', '*')">Remover este quadro</button>"""
            elif parts.path == "/quadro-interno":
                response = """<!doctype html><title>Documento do quadro interno</title>
                <a href="/quadro-destino">Abrir seção interna</a>"""
            elif parts.path == "/quadro-destino":
                response = """<!doctype html><title>Seção aberta no quadro</title>
                <p>Trecho alcançado no quadro interno.</p>"""
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(response.encode())

        def do_POST(self):
            self.server.upload_methods.append("POST")
            length = int(self.headers.get("Content-Length", "0"))
            if self.path in {"/login-controlado", "/login-controlado?etapas", "/codigo-local"} and 0 < length < 1024:
                fields = parse_qs(self.rfile.read(length).decode("ascii"))
                if self.path == "/codigo-local":
                    valid = fields == {"codigo": [CODE]} and "acesso=pendente" in self.headers.get("Cookie", "")
                else:
                    valid = fields == {"email": [LOGIN_USER], "senha": [PASSWORD]}
                if not valid:
                    self.send_error(400)
                    return
                pending = self.path.endswith("?etapas")
                state = "pendente" if pending else "confirmado"
                self.send_response(303)
                self.send_header("Location", "/aguarde-local" if pending else "/sessao-local")
                self.send_header("Set-Cookie", f"acesso={state}; HttpOnly; SameSite=Lax; Path=/")
                self.end_headers()
                return
            if self.path != "/enviar-webview2" or not 0 < length < 1024 * 1024:
                self.send_error(400)
                return
            header = f'Content-Type: {self.headers.get("Content-Type")}\r\n\r\n'.encode("ascii")
            message = BytesParser(policy=policy.default).parsebytes(header + self.rfile.read(length))
            parts = {part.get_param("name", header="content-disposition"): part for part in message.iter_parts()}
            document = parts["documento"]
            self.server.received_file = (document.get_filename(), document.get_payload(decode=True),
                                         parts["evento"].get_payload(decode=True))
            self.server.received_frame = parts["quadro"].get_content()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<title>Recebimento confirmado</title><p>Formulario recebido.</p>")

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.authentication_attempts = []
        server.upload_methods = []
        server.visits = 0
        server.window_states = []
        server.query = None
        server.frame_source_ids = count(1)
        server.frame_sources = {}
        server.loading = Event()
        server.release = Event()
        server.link_loading = Event()
        server.link_release = Event()
        server.attachment_loading = Event()
        server.attachment_release = Event()
        server_thread = Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            yield server
        finally:
            server.release.set()
            server.link_release.set()
            server.attachment_release.set()
            server.shutdown()
            server_thread.join()


def launch_address(hwnd, trace, address):
    type_text(hwnd, "\x1b")
    trace.expect(type="message", text="Menu do Webvox.", speak=False)
    type_text(hwnd, "t")
    trace.expect(type="message", text="Endereço HTTP ou HTTPS, ou caminho absoluto de um arquivo HTML.")
    time.sleep(0.2)
    type_text(hwnd, address + "\r")


def exercise_links(hwnd, trace, origin):
    launch_address(hwnd, trace, origin + "/elos")
    trace.expect(type="message", text="Índice de notícias de teste", speak=True)
    presses = []
    for _ in range(12):
        presses.append(press(hwnd, 0x27))
        time.sleep(0.020)
    timings = []
    deliveries = []
    for index, sent in enumerate(presses, 1):
        key = trace.expect(type="key", key="004d")
        event = trace.expect(type="reading", text=f"Notícia {index}")
        timings.append(event["time"] - sent)
        deliveries.append(key["time"] - sent)
    heard = trace.expect(type="message", text="Notícia 12", speak=True)
    slowest = timings.index(max(timings))
    print(f"12 elos no índice. Média {mean(timings) * 1000:.2f} ms, pico {max(timings) * 1000:.2f} ms "
          f"no elo {slowest + 1}, dos quais {deliveries[slowest] * 1000:.2f} ms até ler a tecla.", flush=True)
    assert heard["time"] - presses[-1] < 0.085
    assert min(timings) >= 0 and max(timings) < 0.010, timings
    press(hwnd, 0x25)
    trace.expect(type="key", key="004b")
    trace.expect(type="reading", item=event["item"], text="Notícia 12")
    trace.expect(type="message", text="Notícia 12", speak=True)
    press(hwnd, 0x08)
    trace.expect(type="reading", text="Notícia 11")
    press(hwnd, 0x27)
    trace.expect(type="reading", item=event["item"], text="Notícia 12")
    press(hwnd, 0x0D)
    trace.expect(type="reading", text="Resultado de busca do ensaio")
    print("Esquerda repetiu o mesmo elo. Backspace recuou um elo e Direita voltou ao elo escolhido.", flush=True)


def exercise_slow_link(hwnd, trace, server, origin=None):
    if origin:
        launch_address(hwnd, trace, origin + "/elos-lentos")
    trace.expect(type="reading", text="Índice de elos lentos")
    go_to_page_start(hwnd)
    trace.expect(type="reading", text="Índice de elos lentos")
    press(hwnd, 0x27)
    trace.expect(type="reading", text="Abrir elo lento")
    press(hwnd, 0x0D)
    assert server.link_loading.wait(6)
    try:
        for _ in range(2):
            cue = trace.expect(type="audio_started", event="loading_click")
            trace.expect(type="audio_device", sequence=cue["sequence"], accepted=True)
        sent = press(hwnd, 0x28)
        trace.expect(type="message", text="0 por cento.", speak=True)
        type_text(hwnd, "s")
        trace.expect(type="message", text="0 por cento.", speak=True)
        assert not any(event["type"] == "reading" and event["time"] >= sent for event in trace.events())
    finally:
        server.link_release.set()
    arrived = trace.expect(type="reading", text="Chegada do elo lento")
    time.sleep(0.4)
    assert not any(event.get("event") == "loading_click" and arrived["time"] <= event["time"]
                   for event in trace.events())
    type_text(hwnd, "v")
    trace.expect(type="audio", event="back", file="som/Webvox/Wbvolpag.wav")
    trace.expect(type="reading", text="Abrir elo lento")
    print("O elo lento tocou os cliques, informou 0, abriu após a carga e restaurou a posição ao voltar.", flush=True)


def exercise_form_reset(hwnd, trace):
    launch_address(hwnd, trace, (ROOT / "testes/paginas/dinamica.html").as_uri())
    trace.expect(type="reading", kind="title", text="Formulário dinâmico de teste")
    press(hwnd, 0x74)
    trace.expect(type="message", text="Procurar texto na representação da página.")
    type_text(hwnd, "Limpar\r")
    trace.expect(type="reading", kind="button", text="Limpar")
    type_text(hwnd, "s")
    trace.expect(type="audio", event="form_reset", file="som/Webvox/Wbrestad.wav")
    trace.expect(type="reading", kind="form", text="Cadastro")


def exercise_cancelled_link(hwnd, trace, server, keep_loading):
    trace.expect(type="reading", text="Índice de elos lentos")
    go_to_page_start(hwnd)
    trace.expect(type="reading", text="Índice de elos lentos")
    press(hwnd, 0x27)
    origin = trace.expect(type="reading", text="Abrir elo lento")
    press(hwnd, 0x0D)
    assert server.link_loading.wait(6)
    try:
        trace.expect(type="audio_started", event="loading_click")
        type_text(hwnd, "\x1b")
        trace.expect(type="audio", event="cancel_loading", file="som/Webvox/WBCANCEL.wav")
        trace.expect(type="message", text="Cancelar o carregamento? S confirma e N continua.")
        type_text(hwnd, "n" if keep_loading else "s")
        if keep_loading:
            trace.expect(type="audio_started", event="loading_click")
        else:
            trace.expect(type="audio", event="ftp_interrupted", file="som/Webvox/Wbrecint.wav")
            trace.expect(type="reading", text="Abrir elo lento", item=origin["item"])
            type_text(hwnd, "v")
            trace.expect(type="message", text="Já está na primeira página.")
    finally:
        server.link_release.set()
    if keep_loading:
        trace.expect(type="reading", text="Chegada do elo lento")
    else:
        press(hwnd, 0x25)
        trace.expect(type="reading", text="Abrir elo lento", item=origin["item"])


def test_reading_while_resources_load(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "elos-lentos?secundario", webview2=webview2) as (hwnd, trace, server):
        title = "Índice de elos lentos"
        trace.expect(type="reading", text=title)
        go_to_page_start(hwnd)
        trace.expect(type="reading", text=title)
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Abrir elo lento")
        sent = press(hwnd, 0x0D)
        assert server.link_loading.wait(6)
        try:
            opened = trace.expect(type="snapshot", selected="Chegada do elo lento")
            assert opened["time"] - sent < 3, "A abertura esperou pelo recurso assíncrono."
            trace.expect(type="reading", text="Chegada do elo lento")
            press(hwnd, 0x27)
            link = trace.expect(type="reading", text="Elo disponível para leitura")
        finally:
            server.link_release.set()
        trace.expect(type="snapshot", document=opened["document"], selected=link["text"])
        press(hwnd, 0x28)
        trace.expect(type="reading", text="Trecho atualizado pelo recurso.")
        type_text(hwnd, "v")
        trace.expect(type="reading", text="Abrir elo lento")
    engine = "WebView2" if webview2 else "ChromeDriver"
    print(f"{engine} abriu em {opened['time'] - sent:.2f} s com o recurso pendente e atualizou o texto sem perder o elo.")


def test_interruptible_liane(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "leitura-com-liane",
                         webview2=webview2, profile="resumido") as (hwnd, trace, _):
        trace.expect(type="speech", api=3, active=True)
        title = trace.expect(type="reading", text="Título para testar a voz Liane")
        title_audio = trace.expect(type="audio_started", event="liane")
        title_playback = trace.expect(type="audio_device", sequence=title_audio["sequence"], accepted=True)
        first = trace.expect(type="reading", text=lambda value: value.startswith("Primeiro parágrafo"))
        assert first["time"] - title_playback["time"] >= title_audio["duration"] - 0.025
        speech = trace.expect(type="audio_started", event="liane")
        trace.expect(type="audio_device", sequence=speech["sequence"], accepted=True)
        sent = press(hwnd, 0x28)
        second = trace.expect(type="reading", text="Segundo parágrafo da leitura contínua.")
        stop_trace = Trace(trace_file)
        stopped = stop_trace.expect(type="audio_stop_requested", event="liane", time=lambda value: value >= sent)
        cut = stop_trace.expect(type="audio_device_stop", sequence=stopped["sequence"], accepted=True)
        delay = max(second["time"], cut["time"]) - sent
        assert delay <= 0.004, delay
        resumed = trace.expect(type="audio_started", event="liane")
        trace.expect(type="audio_device", sequence=resumed["sequence"], accepted=True)
        press(hwnd, 0x25)
        trace.expect(type="reading", text=second["text"], item=second["item"])
        assert title["item"] != second["item"]
    engine = "WebView2" if webview2 else "ChromeDriver"
    print(f"{engine}: a leitura aguardou o título e a seta avançou e cortou a fala em {delay * 1000:.2f} ms.")


def test_liane_abandons_pending_phrase(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "sintese-liane", webview2=webview2,
                         profile="resumido") as (hwnd, trace, _):
        trace.expect(type="reading", text="Ensaio de síntese")
        trace.expect(type="audio_started", event="liane")
        abandoned = trace.expect(type="reading", text=lambda value: value.startswith("Síntese a descartar"))
        first = trace.expect(type="audio_started", event="liane")
        trace.expect(type="audio_device", sequence=first["sequence"], accepted=True)
        assert first["time"] - abandoned["time"] <= 0.095, first["time"] - abandoned["time"]
        sent = press(hwnd, 0x28)
        selected = trace.expect(type="reading", text="Trecho depois da síntese cancelada.")
        assert selected["time"] - sent <= 0.004, selected["time"] - sent
        played = trace.expect(type="audio_started", event="liane")
        assert played["duration"] < 5
        device = trace.expect(type="audio_device", sequence=played["sequence"], accepted=True)
        # A fala do título permite preparar tanto o parágrafo quanto a linha
        # depois dele. Cronometre desde o envio da tecla até o aceite do som.
        delay = device["time"] - sent
        assert 0 <= delay <= 0.004, delay
        assert [event["sequence"] for event in trace.events() if event["type"] == "audio_started"
                and event.get("event") == "liane" and abandoned["time"] <= event["time"] <= device["time"]] == [
                    first["sequence"], played["sequence"]]
    engine = "WebView2" if webview2 else "ChromeDriver"
    print(f"{engine}: da seta que interrompeu o parágrafo longo até o WinMM aceitar a nova fala, {delay * 1000:.2f} ms.")


def test_liane_arrows(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "liane-setas", webview2=webview2,
                         profile="resumido") as (hwnd, trace, _):
        trace.expect(type="reading", text="Teste de setas com a Liane")
        trace.expect(type="audio_started", event="liane")
        # O título continua tocando enquanto a primeira linha é preparada.
        time.sleep(0.08)
        times = []
        for number in range(1, 25):
            sent = press(hwnd, 0x28)
            trace.expect(type="reading", text=f"Linha de leitura número {number}.")
            played = trace.expect(type="audio_started", event="liane")
            device = trace.expect(type="audio_device", sequence=played["sequence"], accepted=True)
            times.append(1000 * (device["time"] - sent))
            time.sleep(0.05)
        assert min(times) >= 0 and mean(times) <= 1 and max(times) <= 4, times
        sent = []
        for _ in range(48):
            sent.append(press(hwnd, 0x28))
            time.sleep(0.010)
        delay = []
        for number, start in enumerate(sent, 25):
            selected = trace.expect(type="reading", text=f"Linha de leitura número {number}.")
            delay.append(1000 * (selected["time"] - start))
        played = trace.expect(type="audio_started", event="liane")
        device = trace.expect(type="audio_device", sequence=played["sequence"], accepted=True)
        assert min(delay) >= 0 and mean(delay) <= 1 and max(delay) <= 4, delay
        assert device["time"] - sent[-1] <= .095
        spoken = [event["text"] for event in trace.events() if event["time"] >= sent[1]
                  and event["type"] == "message" and event["speak"]]
        assert spoken == ["Linha de leitura número 72."], spoken
    engine = "WebView2" if webview2 else "ChromeDriver"
    print(f"{engine}: 24 setas até a Liane no WinMM, média {mean(times):.3f} ms, máximo {max(times):.3f} ms. "
          f"Na série de 48 setas, seleção em até {max(delay):.3f} ms, sem falas intermediárias acumuladas.")


def test_liane_reads_entire_paragraph(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "liane-continuada", webview2=webview2,
                         profile="resumido") as (_hwnd, trace, _):
        trace.expect(type="reading", text="Leitura em partes")
        trace.expect(type="reading", text=lambda value: value.endswith("Até o fim."))
        first = trace.expect(type="audio_started", event="liane")
        trace.expect(type="audio_device", sequence=first["sequence"], accepted=True)
        last = trace.expect(type="audio_started", event="liane", timeout=max(18, first["duration"] + 5))
        last_played = trace.expect(type="audio_device", sequence=last["sequence"], accepted=True)
        assert last["time"] - first["time"] >= first["duration"] - 0.025
        following = trace.expect(type="reading", text="Parágrafo seguinte da leitura.",
                                 timeout=max(18, last["duration"] + 5))
        assert following["time"] - last_played["time"] >= last["duration"] - 0.025
    engine = "WebView2" if webview2 else "ChromeDriver"
    print(f"{engine}: leu as duas partes do mesmo parágrafo antes de avançar o cursor.")


def test_launch(folder, data, trace_file, batches):
    executable = folder / "Webvox.exe"
    files = [executable, folder / "runtime/pythonw.exe", folder / "vendor/dvcs/_dvcs.pyd",
             folder / "navegador/google/GoogleWebView.exe", folder / "navegador/google/WebView2Loader.dll"]
    manifest_file = folder / "docs/chrome-for-testing-win32.json"
    chrome_options = []
    if manifest_file.is_file():
        version = json.loads(manifest_file.read_text(encoding="utf-8"))["version"]
        files.extend((folder / "navegador/chrome-win32/chrome.exe",
                      folder / "navegador/chromedriver-win32/chromedriver.exe"))
    else:
        version = None
        driver = which("chromedriver")
        assert driver, "Instale o ChromeDriver para testar o modo Chrome do pacote leve."
        chrome_options = ["--driver", driver]
    assert all(pe_i386(path) for path in files)
    assert len(list((folder / "som").rglob("*.wav"))) == 246
    assert not list(folder.rglob("*.py"))
    trace_file.unlink(missing_ok=True)
    env = {**os.environ, "PATH": str(Path(os.environ["SystemRoot"]) / "System32")}
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    with isolated_desktop() as desktop, search_provider() as search:
        origin = f"http://127.0.0.1:{search.server_port}"
        provider = origin + "/busca"
        list_file = data / "Buscador.ini"
        list_file.write_text(provider + "=Resultado local\n", encoding="cp1252")
        output = data / "resultado"
        child = DesktopProcess(desktop, [executable, "--chrome-padrao", *chrome_options,
                                         "--registro", trace_file, "--dados", data,
                                         "--perfil-sonoro", "normal", "--sem-importar-dosvox",
                                         "--downloads", data / "recebidos",
                                         "--buscador", provider, "--lista-buscador", list_file,
                                         "--saida-buscador", output, ROOT / "testes/paginas/inicio.html"], data, env)
        try:
            def find_window():
                return next((h for pid in direct_children(child.pid) for h, _, name in windows(pid)
                             if name.casefold() == "dvwincrt"), None)

            hwnd = wait_for(find_window, timeout=25)
            trace = Trace(trace_file)
            speech = trace.expect(type="speech")
            assert any(handle == hwnd and title == "Webvox" for pid in direct_children(child.pid)
                       for handle, title, _ in windows(pid)), "O título da janela DVCS deve ser Webvox."
            if speech["configured"] and speech["api"] == 3:
                assert speech["active"]
            browser = trace.expect(type="browser")
            driver_version = browser["driver"].split(" ", 1)[0]
            if version:
                assert driver_version == browser["version"] == version
            else:
                assert driver_version.split(".")[0] == browser["version"].split(".")[0]
            trace.expect(type="message", text="Primeiro parágrafo com trecho em negrito.", speak=True)
            for _ in range(batches):
                exercise_repeat(hwnd, trace, count=24, limit=0.004, device_limit=0.004, preferred_mean=0.0005)
            launch_address(hwnd, trace, origin + "/lenta")
            assert search.loading.wait(6)
            try:
                for key in ("l", "\b"):
                    type_text(hwnd, key)
                    trace.expect(type="message", text="0 por cento.", speak=True)
                pressed = press(hwnd, 0x28)
                arrow = trace.expect(type="key", key=("0050", "0072"))
                progress = trace.expect(type="message", text="0 por cento.", speak=True)
                delay = progress["time"] - pressed
                assert delay <= .020, f"Seta com resposta HTTP retida demorou {delay * 1000:.1f} ms."
                print(f"Consulta de progresso em {delay * 1000:.1f} ms com resposta HTTP retida "
                      f"({(progress['time']-arrow['time'])*1000:.1f} ms após ler a tecla).", flush=True)
            finally:
                search.release.set()
            trace.expect(type="reading", text="Página lenta recebida")
            exercise_slow_link(hwnd, trace, search, origin)
            exercise_form_reset(hwnd, trace)
            launch_address(hwnd, trace, "pesquisa de teste")
            trace.expect(type="reading", text="Resultado de busca do ensaio")
            assert search.query == ["pesquisa de teste"]
            launch_address(hwnd, trace, origin + "/anexo")
            trace.expect(type="message", text="1 de 1. Salvar arquivo")
            press(hwnd, 0x0D)
            trace.expect(type="message", text="Informe onde salvar o arquivo.")
            press(hwnd, 0x0D)
            saved = data / "recebidos" / "original.bin"
            trace.expect(type="message", text=f"Arquivo gravado em {saved}.")
            assert saved.read_bytes() == b"Original do Chrome\x00\xff"
            type_text(hwnd, "l")
            trace.expect(type="reading", text="Resultado de busca do ensaio")
            exercise_links(hwnd, trace, origin)
            type_text(hwnd, "\x1b")
            trace.expect(type="message", text="Menu do Webvox.", speak=False)
            type_text(hwnd, "b")
            trace.expect(type="message", text="1 de 2. Original")
            press(hwnd, 0x28)
            trace.expect(type="message", text="2 de 2. Texto")
            press(hwnd, 0x25)
            trace.expect(type="message", text="2 de 2. Texto")
            press(hwnd, 0x27)
            press(hwnd, 0x0D)
            trace.expect(type="message", text="Incluir os endereços dos elos?")
            type_text(hwnd, "s")
            trace.expect(type="audio", event="batch_first_saved", file="som/Webvox/WBOKGRAV.wav")
            trace.expect(type="audio", event="batch_complete", file="som/Webvox/WBJACONS.wav")
            trace.expect(type="message", text=f"Buscador. 1 páginas gravadas em {output}.")
            assert "Resultado de busca do ensaio" in (output / "Resultado local.txt").read_text(encoding="utf-8-sig")
            type_text(hwnd, "q")
            trace.expect(type="audio", event="exit")
            assert child.wait(12) == 0
        finally:
            child.close()
    print(f"Webvox.exe x86 iniciou com Chrome {browser['version']} e ChromeDriver {driver_version} e encerrou com código 0.")


def test_profile(folder, data):
    executable = folder / "Webvox.exe"
    with isolated_desktop() as desktop, search_provider() as server:
        origin = f"http://127.0.0.1:{server.server_port}"
        configuration = [executable, "--dados", data]
        preparation = DesktopProcess(desktop, [*configuration, "--preparar-perfil-chrome", origin + "/sessao-iniciar"],
                                     data)
        try:
            def prepared_window():
                runtimes = direct_children(preparation.pid)
                return next((h for runtime in runtimes for pid in direct_children(runtime) for h, title, name in windows(pid)
                             if name.startswith("Chrome_WidgetWin") and "Sessão local criada" in title), None)

            hwnd = wait_for(prepared_window, timeout=25)
            assert USER.PostMessageW(hwnd, 0x0010, 0, 0)
            assert preparation.wait(20) == 0
        finally:
            preparation.close()

        for run, (options, title) in enumerate(((["--chrome-padrao"], "Sessão local ausente"),
                                                 (["--perfil-chrome"], "Sessão local conservada"),
                                                 (["--perfil-chrome"], "Sessão local conservada")), start=1):
            log = data / f"perfil-{run}.jsonl"
            child = DesktopProcess(desktop, [*configuration, *options, "--sem-importar-dosvox", "--registro", log,
                                             origin + "/sessao-consultar"], data)
            try:
                Trace(log).expect(type="reading", text=title)

                def application_window():
                    return next((h for pid in direct_children(child.pid) for h, _, name in windows(pid)
                                 if name.casefold() == "dvwincrt"), None)

                type_text(wait_for(application_window), "q")
                assert child.wait(15) == 0
            finally:
                child.close()
    print("A preparação manual e duas aberturas do Webvox compartilharam a sessão local. O modo temporário ficou isolado.")


@contextmanager
def browser_fixture(folder, data, trace_file, path, *, webview2=True, profile=None, options=()):
    trace_file.unlink(missing_ok=True)
    with isolated_desktop() as desktop, search_provider() as server:
        address = f"http://127.0.0.1:{server.server_port}/{path}"
        args = [folder / "Webvox.exe", "--registro", trace_file, "--dados", data,
                "--downloads", data / "recebidos", "--sem-importar-dosvox"]
        if not webview2:
            args.append("--chrome-padrao")
        if profile:
            args.extend(("--perfil-sonoro", profile))
        child = DesktopProcess(desktop, [*args, *options, address], data)
        try:
            def find_window():
                return next((h for pid in direct_children(child.pid) for h, _, name in windows(pid)
                             if name.casefold() == "dvwincrt"), None)

            hwnd = wait_for(find_window, timeout=25)
            trace = Trace(trace_file)
            yield hwnd, trace, server
            type_text(hwnd, "q")
            assert child.wait(15) == 0
            assert not any(event.get("event") == "load_error" for event in trace.events())
        finally:
            child.close()


def test_media(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "midia", webview2=webview2, profile="normal") as (hwnd, trace, _):
        trace.expect(type="reading", text="Mídia da página")
        for key, text in (("z", "Reprodução automática ligada."), ("z", "Reprodução automática desligada."),
                          ("k", "Reproduzindo."), ("k", "Reprodução pausada."),
                          (".", lambda value: value.startswith("Posição 00:1")),
                          ("j", lambda value: value.startswith("Posição 00:0")),
                          ("+", "Volume 60 por cento."), ("-", "Volume 50 por cento."),
                          ("u", "Som desligado."), ("u", "Som ligado.")):
            type_text(hwnd, key)
            trace.expect(type="message", text=text)
        go_to_page_start(hwnd)
        trace.expect(type="reading", text="Mídia da página")
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Player no quadro")
        press(hwnd, 0x0D)
        trace.expect(type="reading", text="Mídia do quadro")
        for key, text in (("k", "Reproduzindo."), ("k", "Reprodução pausada.")):
            type_text(hwnd, key)
            trace.expect(type="message", text=text)
    print(f"{'WebView2' if webview2 else 'ChromeDriver'}: reprodução, pausa, saltos, volume e mudo pela janela DVCS.")


def test_webview_batch(folder, data, trace_file):
    list_file = data / "Buscador.ini"
    output = data / "resultado"
    options = ("--lista-buscador", list_file, "--saida-buscador", output)
    with browser_fixture(folder, data, trace_file, "busca", profile="normal", options=options) as (hwnd, trace, server):
        origin = f"http://127.0.0.1:{server.server_port}"
        list_file.write_text(f"{origin}/busca=Resultado local\n", encoding="cp1252")
        assert trace.expect(type="browser")["driver"] is None
        trace.expect(type="reading", text="Resultado de busca do ensaio")
        type_text(hwnd, "\x1b")
        trace.expect(type="message", text="Menu do Webvox.", speak=False)
        for key, filename in (("o", "Resultado local.htm"), ("t", "Resultado local.txt")):
            type_text(hwnd, "b")
            trace.expect(type="message", text="1 de 2. Original")
            type_text(hwnd, key)
            if key == "t":
                trace.expect(type="message", text="Incluir os endereços dos elos?")
                type_text(hwnd, "s")
            trace.expect(type="message", text=f"Buscador. 1 páginas gravadas em {output}.")
            assert b"Resultado de busca do ensaio" in (output / filename).read_bytes()
    print("O Buscador usou o WebView2 e gravou o HTML original e o texto pelo teclado.")


def test_authentication(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "indice-autenticacao", profile="normal", webview2=webview2) as (hwnd, trace, server):
        trace.expect(type="reading", text="Índice de autenticação")
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Abrir e cancelar")
        press(hwnd, 0x0D)
        trace.expect(type="audio", event="http_authentication")
        trace.expect(type="message", text="Conta. Enter confirma e Escape cancela.")
        press(hwnd, 0x1B)
        trace.expect(type="message", text="Autenticação cancelada.")
        trace.expect(type="message", text="O servidor de 127.0.0.1 respondeu com erro HTTP 401.")
        type_text(hwnd, "v")
        trace.expect(type="reading", text="Abrir e cancelar")
        cancelled = [value for path, value in server.authentication_attempts if path == "/auth/cancelar"]
        assert cancelled and all(value is None for value in cancelled)

        press(hwnd, 0x27)
        trace.expect(type="reading", text="Abrir página protegida")
        press(hwnd, 0x0D)
        for event, password in (("http_authentication", "senha-incorreta"), ("http_authentication_rejected", "senha-de-teste")):
            trace.expect(type="audio", event=event)
            trace.expect(type="audio", event="http_account")
            trace.expect(type="message", text="Conta. Enter confirma e Escape cancela.")
            type_text(hwnd, "conta-de-teste\r")
            trace.expect(type="audio", event="http_password")
            trace.expect(type="message", text="Digite a senha. A digitação fica oculta. Enter conclui.")
            type_text(hwnd, password + "\r")
        trace.expect(type="reading", text="Conta autenticada")
        type_text(hwnd, "v")
        trace.expect(type="reading", text="Abrir página protegida")
        assert [value for path, value in server.authentication_attempts if path == "/auth/entrar" and value] == [
            "Basic " + b64encode(b"conta-de-teste:senha-incorreta").decode("ascii"),
            "Basic " + b64encode(b"conta-de-teste:senha-de-teste").decode("ascii"),
        ]
        log = trace_file.read_text(encoding="utf-8")
        assert all(word not in log for word in ("conta-de-teste", "senha-incorreta", "senha-de-teste"))
    engine = "WebView2" if webview2 else "ChromeDriver"
    print(f"{engine} aceitou cancelar, rejeitou a senha incorreta, retomou a navegação e preservou o elo ao voltar.")


def test_request_language(folder, data):
    import sys

    sys.path.insert(0, str(ROOT))
    from driver import Browser
    from webview2 import WebViewBrowser

    language = "fr-CA,fr;q=0.625,en;q=0.3"
    with search_provider() as server:
        origin = f"http://127.0.0.1:{server.server_port}"
        browsers = (Browser, partial(WebViewBrowser, folder / "navegador/google/GoogleWebView.exe", data / "idioma"))
        for start in browsers:
            with start(accept_language=language) as browser:
                browser.navigate(origin + "/idioma-redirecionado")
                page = browser.snapshot()
                assert page["url"] == origin + "/idioma-principal"
                assert page["items"][0]["text"] == language, page["items"][0]["text"]
                frame = next(item for item in page["items"] if item["kind"] == "frame")
                browser.enter_frame(frame)
                frame = browser.snapshot()
                assert frame["items"][0]["text"] == language, frame["items"][0]["text"]
                browser.focus_frames(())
                link = next(item for item in browser.snapshot()["items"] if item["kind"] == "link")
                browser.activate_link(link)
                destination = browser.snapshot()
                assert destination["url"] == origin + "/idioma-nova-aba"
                assert destination["items"][0]["text"] == language, destination["items"][0]["text"]
                print(browser.capabilities["browserName"], "enviou o idioma e as prioridades no redirecionamento, quadro e nova aba.")


def test_link_beep(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "bipe-de-elos", profile="normal", webview2=webview2) as (hwnd, trace, _):
        trace.expect(type="reading", text="Sinal de localização por elos")
        go_to_page_start(hwnd)
        trace.expect(type="reading", text="Sinal de localização por elos")
        for text in ("Elo comum", "Elo ARIA de título", "Área do mapa"):
            sent = press(hwnd, 0x27)
            trace.expect(type="reading", text=text, kind="link")
            cue = trace.expect(type="audio_started", link_beep=True)
            trace.expect(type="audio_device", sequence=cue["sequence"], accepted=True)
            finish = trace.expect(type="cue_finished", sequence=cue["sequence"])
            spoken = trace.expect(type="message", text=text, speak=True)
            assert cue["time"] < finish["time"] <= spoken["time"]
            assert cue["time"] - sent < 0.020
        press(hwnd, 0x71)
        trace.expect(type="message", text="Sinal de elos desativado.")
        press(hwnd, 0x25)
        trace.expect(type="reading", text="Área do mapa")
        trace.expect(type="message", text="Área do mapa", speak=True)
        press(hwnd, 0x71)
        trace.expect(type="message", text="Sinal de elos ativado.")
        type_text(hwnd, "s")
        trace.expect(type="reading", text="Área do mapa")
        cue = trace.expect(type="audio_started", event="link_beep", link_beep=True)
        trace.expect(type="audio_device", sequence=cue["sequence"], accepted=True)
        trace.expect(type="message", text="Área do mapa", speak=True)
        type_text(hwnd, "mm")
        profile = trace.expect(type="message", text="Perfil sonoro resumido.")
        press(hwnd, 0x25)
        trace.expect(type="reading", text="Área do mapa")
        spoken = trace.expect(type="message", text="Área do mapa", speak=True)
        assert not any(e.get("link_beep") and profile["time"] <= e["time"] <= spoken["time"] for e in trace.events())
    print("WebView2" if webview2 else "ChromeDriver", "tocou o bipe antes dos três rótulos no Normal. F2 alternou o sinal e o Resumido leu sem bipe.")


def test_webview_dialogs(folder, data, trace_file):
    with browser_fixture(folder, data, trace_file, "dialogo-carregamento") as (hwnd, trace, _):
        notice = "Diálogo da página. Aviso durante a abertura. S confirma e N cancela."
        trace.expect(type="message", text=notice)
        type_text(hwnd, "s")
        trace.expect(type="reading", text="Página local com aviso")
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Voltar ao índice local", kind="link")
        press(hwnd, 0x0D)
        trace.expect(type="reading", text="Diálogos na página local")
        for response, result in (("s", "Escolha confirmada"), ("n", "Escolha cancelada")):
            go_to_page_start(hwnd)
            trace.expect(type="reading", text="Diálogos na página local")
            press(hwnd, 0x27)
            trace.expect(type="reading", text="Abrir confirmação", kind="button")
            press(hwnd, 0x0D)
            trace.expect(type="message", text="Diálogo da página. Confirma a escolha no navegador? S confirma e N cancela.")
            type_text(hwnd, response)
            trace.expect(type="snapshot", selected="Abrir confirmação")
            press(hwnd, 0x28)
            trace.expect(type="reading", text=result)
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Abrir página com aviso", kind="link")
        press(hwnd, 0x0D)
        trace.expect(type="message", text=notice)
        type_text(hwnd, "s")
        trace.expect(type="reading", text="Página local com aviso")
        type_text(hwnd, "v")
        trace.expect(type="reading", text="Abrir página com aviso", kind="link")
    print("WebView2 retomou a abertura inicial, recebeu S e N da janela DVCS e voltou ao elo após um aviso.")


def test_reading_profiles(folder, data, trace_file):
    with browser_fixture(folder, data, trace_file, "perfis-de-leitura", profile="normal") as (hwnd, trace, _):
        trace.expect(type="audio_profile", mode="normal")
        trace.expect(type="reading", kind="title")
        trace.expect(type="audio", event="tag:normal:HTML", file="som/Somtags/Plugin.wav")
        trace.expect(type="audio", event="tag:normal:TITLE", file="som/Somtags/Lembrete.wav")
        trace.expect(type="message", text="Página de ensaio dos perfis", speak=True)
        go_to_page_start(hwnd)
        trace.expect(type="audio", event="first", file="som/Webvox/Wbinitxt.wav")
        trace.expect(type="message", text="Página de ensaio dos perfis", speak=True)
        press(hwnd, 0x27)
        link = trace.expect(type="reading", text="Elo de ensaio", kind="link")
        trace.expect(type="audio_started", event="tag:normal:A HREF", file="som/Somtags/Tchi.wav")
        trace.expect(type="message", text="Elo de ensaio", speak=True)
        press(hwnd, 0x24)
        trace.expect(type="message", text=lambda tags: "A HREF" in tags.split(", "))
        check_spelling(hwnd, trace)
        press(hwnd, 0x72)
        address = trace.expect(type="message", text=lambda text: text.endswith("/perfis-de-leitura"), speak=True)
        exercise_field_navigation(hwnd, trace, len(address["text"]))
        press(hwnd, 0x78)
        trace.expect(type="screen_review_open", lines=lambda lines: lines > 1)
        press(hwnd, 0x28)
        press(hwnd, 0x27)
        type_text(hwnd, "\x1b")
        trace.expect(type="screen_review_close")
        trace.expect(type="reading", text="Cadastro de ensaio", kind="form")
        go_to_page_start(hwnd)
        trace.expect(type="reading", text="Página de ensaio dos perfis")
        press(hwnd, 0x27)
        current = trace.expect(type="reading", text="Elo de ensaio", item=link["item"])
        trace.expect(type="audio_started", event="tag:normal:A HREF", file="som/Somtags/Tchi.wav")
        trace.expect(type="message", text="Elo de ensaio", speak=True)
        check_spoken_repetition(hwnd, trace, current)
        check_form_profile(hwnd, trace, "normal")
        type_text(hwnd, "m")
        trace.expect(type="message", text="Perfil sonoro detalhado.")
        go_to_page_start(hwnd)
        trace.expect(type="audio", event="tag:detalhado:TITLE", file="som/Somtags/Detalhe/Title.wav")
        trace.expect(type="message", text="Página de ensaio dos perfis", speak=True)
        press(hwnd, 0x27)
        current = trace.expect(type="reading", text="Elo de ensaio")
        trace.expect(type="audio", event="tag:detalhado:A HREF", file="som/Somtags/Tchi.wav")
        trace.expect(type="message", text="Elo de ensaio", speak=True)
        check_spoken_repetition(hwnd, trace, current)
        check_form_profile(hwnd, trace, "detalhado")
        type_text(hwnd, "m")
        changed = trace.expect(type="message", text="Perfil sonoro resumido.")
        go_to_page_start(hwnd)
        trace.expect(type="reading", text="Página de ensaio dos perfis")
        press(hwnd, 0x27)
        trace.expect(type="message", text="Elo de ensaio", speak=True)
        press(hwnd, 0x27)
        trace.expect(type="edit_start", multiline=False)
        type_text(hwnd, "\x1b")
        trace.expect(type="edit_end", key="1b")
        press(hwnd, 0x27)
        checkbox = trace.expect(type="reading", text="Receber notícias")
        trace.expect(type="message", text="Receber notícias. Marcado.", speak=True)
        check_spoken_repetition(hwnd, trace, checkbox)
        press(hwnd, 0x27)
        trace.expect(type="message", text="Botão Enviar cadastro.", speak=True)
        press(hwnd, 0x28)
        trace.expect(type="message", text="Fim do formulário", speak=True)
        assert not any(event["type"] == "audio_started" and event["time"] > changed["time"]
                       and event.get("event") != "liane"
                       for event in trace.events())
    print("Home e F3 soletraram no portátil. F9 revisou o bloco e retomou a leitura. "
          "Esquerda repetiu a linha sem avisos sonoros. O aviso de formulário tocou no início.")


def check_spelling(hwnd, trace):
    trace.expect(type="inspect_open")
    press(hwnd, 0x27)
    trace.expect(type="inspect_feedback", action="character", position=1)
    press(hwnd, 0x25)
    trace.expect(type="inspect_feedback", action="character", position=0)
    type_text(hwnd, "\x1b")
    trace.expect(type="inspect_close", key="1b")


def check_form_profile(hwnd, trace, mode):
    type_text(hwnd, "f")
    trace.expect(type="reading", text="Cadastro de ensaio", kind="form")
    marker = "Blimblom.wav" if mode == "normal" else "Detalhe/Form.wav"
    trace.expect(type="audio", event=f"tag:{mode}:FORM", file=f"som/Somtags/{marker}")
    trace.expect(type="message", text="Cadastro de ensaio", speak=True)
    type_text(hwnd, "b")
    trace.expect(type="reading", text="Enviar cadastro", kind="button")
    trace.expect(type="audio", event="button")
    trace.expect(type="message", text="Enviar cadastro" if mode == "normal" else "Botão Enviar cadastro.", speak=True)
    press(hwnd, 0x74)
    trace.expect(type="message", text="Procurar texto na representação da página.")
    type_text(hwnd, "Fim do formulário\r")
    trace.expect(type="reading", kind="form_end")
    trace.expect(type="message", text="Fim do formulário", speak=True)


def test_form_toggles(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "marcas", webview2=webview2,
                         profile="normal") as (hwnd, trace, server):
        trace.expect(type="reading", text="Marcas de ensaio")
        checkbox = trace.expect(type="reading", text="Receber avisos", kind="toggle")
        trace.expect(type="audio", event="boxunchecked")
        trace.expect(type="message", text="Receber avisos", speak=True)
        for key, event in (("s", "boxchecked"), ("s", "boxchecked"), ("n", "boxunchecked"), ("\r", "boxchecked")):
            type_text(hwnd, key)
            trace.expect(type="reading", item=checkbox["item"])
            trace.expect(type="audio", event=event, file=f"som/Somtags/controles/{event}.wav")
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Manhã", kind="toggle")
        trace.expect(type="message", text="Manhã. Marcado.")
        press(hwnd, 0x27)
        radio = trace.expect(type="reading", text="Tarde", kind="toggle")
        trace.expect(type="message", text="Tarde. Desmarcado.")
        type_text(hwnd, "s")
        trace.expect(type="reading", item=radio["item"])
        trace.expect(type="message", text="Tarde. Marcado.")
        type_text(hwnd, "n")
        press(hwnd, 0x25)
        trace.expect(type="reading", item=radio["item"])
        trace.expect(type="message", text="Tarde", speak=True)
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Enviar marcas", kind="button")
        trace.expect(type="message", text="Enviar marcas")
        assert getattr(server, "marks_received", None) is None
        press(hwnd, 0x0D)
        trace.expect(type="reading", text="Marcas recebidas")
        assert server.marks_received == {"avisos": ["sim"], "turno": ["tarde"], "alteracoes": ["sim sim sim tarde "]}
        assert not any(event["type"] == "reading_interrupted" and event["item"] == checkbox["item"]
                       for event in trace.events()), "A leitura contínua deve pausar antes de receber a resposta."
    print(f"{'WebView2' if webview2 else 'ChromeDriver'}: marcas, opção exclusiva e envio por Enter verificados.")


def test_textarea(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "editar-area", webview2=webview2,
                         profile="normal") as (hwnd, trace, server):
        trace.expect(type="reading", text="Editor de área de texto")
        go_to_page_start(hwnd)
        trace.expect(type="reading", text="Editor de área de texto")
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Texto do pedido", kind="edit")
        for _ in range(2):
            trace.expect(type="cue_finished", event="tag:normal:INPUT")
        message = trace.expect(type="message", text=lambda text: text.startswith("Texto do pedido"), speak=True)
        assert "Enter para editar" not in message["text"]
        press(hwnd, 0x0D)
        trace.expect(type="edit_start", multiline=True)
        expect_field_line(trace, "Primeira linha")
        press(hwnd, 0x0D)
        expect_field_line(trace, "Remover linha")
        type_text(hwnd, "\x19")
        press(hwnd, 0x26)
        expect_field_line(trace, "Primeira linha")
        press(hwnd, 0x26)
        trace.expect(type="cue_finished", event="edit_boundary")
        press(hwnd, 0x28)
        expect_field_line(trace)
        press(hwnd, 0x76)
        trace.expect(type="audio", event="line_removed", file="som/Webvox/Wblinrem.wav")
        expect_field_line(trace, "Última linha  ")
        press(hwnd, 0x27)
        trace.expect(type="edit_boundary", position=14, length=14)
        trace.expect(type="cue_finished", event="edit_boundary")
        press(hwnd, 0x28)
        trace.expect(type="cue_finished", event="edit_boundary")
        press(hwnd, 0x0D)
        expect_field_line(trace)
        type_text(hwnd, "Acrescentada\x1b")
        trace.expect(type="field_updated")
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Enviar texto", kind="button")
        type_text(hwnd, "s")
        trace.expect(type="reading", text="Área de texto recebida")
        received = server.textarea_received
        assert received["alterada"] == ["sim"], received
        assert received["texto"][0].replace("\r\n", "\n") == "Primeira linha\nÚltima linha  \nAcrescentada", received
    print("O formulário recebeu as três linhas e preservou os espaços da linha original.")


def test_webview_frames(folder, data, trace_file):
    with browser_fixture(folder, data, trace_file, "quadros") as (hwnd, trace, _):
        principal = trace.expect(type="snapshot", selected="Página local de quadros")
        go_to_page_start(hwnd)
        trace.expect(type="reading", text="Página local de quadros")
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Quadro de comparação", kind="frame")
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Quadro de outra origem", kind="frame")
        press(hwnd, 0x0D)
        trace.expect(type="reading", text="Conteúdo do quadro 2")
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Quadro interno", kind="frame")
        press(hwnd, 0x0D)
        trace.expect(type="reading", text="Documento do quadro interno")
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Abrir seção interna", kind="link")
        press(hwnd, 0x0D)
        trace.expect(type="reading", text="Seção aberta no quadro")
        type_text(hwnd, "v")
        trace.expect(type="reading", text="Abrir seção interna", kind="link")
        type_text(hwnd, "v")
        trace.expect(type="reading", text="Quadro interno", kind="frame")
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Remover este quadro", kind="button")
        press(hwnd, 0x0D)
        trace.expect(type="snapshot", document=principal["document"])
        go_to_page_start(hwnd)
        trace.expect(type="reading", text="Página local de quadros")
        type_text(hwnd, "v")
        trace.expect(type="message", text="Já está na primeira página.")
    print("WebView2 leu quadros aninhados de outra origem, voltou ao elo e recuperou o documento principal.")


def test_webview_downloads(folder, data, trace_file):
    with browser_fixture(folder, data, trace_file, "anexos-webview2") as (hwnd, trace, server):
        trace.expect(type="reading", text="Índice local de anexos")
        go_to_page_start(hwnd)
        trace.expect(type="reading", text="Índice local de anexos")
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Receber anexo lento", kind="link")
        press(hwnd, 0x0D)
        try:
            assert server.attachment_loading.wait(5)
            trace.expect(type="download_started")
            time.sleep(.8)
            press(hwnd, 0x27)
            trace.expect(type="message", text=f"50 por cento de {len(WEBVIEW_ATTACHMENT)} bytes. arquivo-webview2.bin")
        finally:
            server.attachment_release.set()
        trace.expect(type="message", text="1 de 1. Salvar arquivo")
        press(hwnd, 0x0D)
        trace.expect(type="message", text="Informe onde salvar o arquivo.")
        press(hwnd, 0x0D)
        saved = data / "recebidos/arquivo-webview2.bin"
        trace.expect(type="message", text=f"Arquivo gravado em {saved}.")
        assert saved.read_bytes() == WEBVIEW_ATTACHMENT
        press(hwnd, 0x27)
        trace.expect(type="reading", text="Próximo elo do índice", kind="link")

        launch_address(hwnd, trace, f"http://127.0.0.1:{server.server_port}/anexo-descartar")
        trace.expect(type="download_started")
        trace.expect(type="message", text="1 de 1. Salvar arquivo")
        press(hwnd, 0x1B)
        trace.expect(type="key", key="1b")
        type_text(hwnd, "l")
        trace.expect(type="reading", text="Próximo elo do índice", kind="link")
        assert sorted(path.name for path in saved.parent.iterdir()) == [saved.name]
    print("WebView2 anunciou o progresso durante a transferência, salvou os bytes originais e descartou o segundo arquivo.")


def test_webview_source(folder, data, trace_file):
    with browser_fixture(folder, data, trace_file, "origem-fonte-webview2") as (hwnd, trace, _):
        trace.expect(type="reading", text="Texto alterado pelo JavaScript.")
        type_text(hwnd, "\x1b")
        trace.expect(type="message", text="Menu do Webvox.", speak=False)
        type_text(hwnd, "o")
        trace.expect(type="message", text="Informe o nome do arquivo a gravar.")
        press(hwnd, 0x0D)
        trace.expect(type="message", text="Página gravada em fonte-webview2.html.")
        assert (data / "fonte-webview2.html").read_bytes() == WEBVIEW_SOURCE
    print("O gravou a fonte HTTP em Windows-1252 após redirecionamento e descompactação, com os bytes originais.")


def save_source_with_keyboard(hwnd, trace, filename):
    type_text(hwnd, "\x1b")
    trace.expect(type="message", text="Menu do Webvox.", speak=False)
    type_text(hwnd, "o")
    trace.expect(type="message", text="Informe o nome do arquivo a gravar.")
    press(hwnd, 0x0D)
    trace.expect(type="message", text=f"Página gravada em {filename}.")


def test_frame_source(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "fontes-quadros", webview2=webview2) as (hwnd, trace, server):
        trace.expect(type="reading", text="Fontes de quadros")
        go_to_page_start(hwnd)
        trace.expect(type="reading", text="Fontes de quadros")
        for label in ("Primeiro quadro de fonte", "Segundo quadro de fonte"):
            press(hwnd, 0x27)
            trace.expect(type="reading", kind="frame", text=label)
        press(hwnd, 0x0D)
        selected = trace.expect(type="reading", kind="title", text=lambda title: title.startswith("Fonte original"))
        assert selected["text"].endswith(" alterada"), selected
        ref = selected["text"].split()[-2]
        save_source_with_keyboard(hwnd, trace, "quadro-fonte.html")
        assert (data / "quadro-fonte.html").read_bytes() == server.frame_sources["/quadro-fonte.html", ref]
        assert sum(path == "/quadro-fonte.html" for path, _ in server.frame_sources) == 2
        type_text(hwnd, "l")
        trace.expect(type="reading")
        go_to_page_start(hwnd)
        trace.expect(type="reading", text=selected["text"])
        press(hwnd, 0x27)
        trace.expect(type="reading", kind="frame", text="Quadro interno de fonte")
        press(hwnd, 0x0D)
        trace.expect(type="reading", text=f"Fonte interna {ref} alterada")
        save_source_with_keyboard(hwnd, trace, "fonte-interna.html")
        assert (data / "fonte-interna.html").read_bytes() == server.frame_sources["/fonte-interna.html", ref]
    engine = "WebView2" if webview2 else "ChromeDriver"
    print(f"{engine} preservou os bytes Windows-1252 dos dois quadros gravados pelo teclado, sem repetir a requisição.")


def test_http_notices(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "avisos-http", webview2=webview2) as (hwnd, trace, _):
        title = "Índice de avisos HTTP"
        trace.expect(type="reading", text=title)
        go_to_page_start(hwnd)
        trace.expect(type="reading", text=title)
        for label, status in (("Abrir acesso recusado", 403), ("Abrir endereço ausente", 404)):
            press(hwnd, 0x27)
            selected = trace.expect(type="reading", kind="link", text=label)
            press(hwnd, 0x0D)
            trace.expect(type="audio", event="http_error", file="som/Webvox/Wbnaopag.wav")
            trace.expect(type="audio", event="http_reply", file="som/Webvox/Wbmsgsrv.wav")
            trace.expect(type="message", text=lambda text: f"HTTP {status}" in text, speak=True)
            type_text(hwnd, "v")
            trace.expect(type="reading", text=label, item=selected["item"])
    engine = "WebView2" if webview2 else "ChromeDriver"
    print(f"{engine} tocou os dois avisos nos erros HTTP 403 e 404. V restaurou os dois elos de origem.")


def test_protocol_notices(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "avisos-http", webview2=webview2,
                         profile="normal") as (hwnd, trace, _):
        title = "Índice de avisos HTTP"
        trace.expect(type="audio", event="contacting", file="som/Webvox/Wbcontac.wav")
        trace.expect(type="reading", text=title)
        go_to_page_start(hwnd)
        trace.expect(type="reading", text=title)
        launch_address(hwnd, trace, "gopher://127.0.0.1/incompativel")
        trace.expect(type="audio", event="unsupported_protocol", file="som/Webvox/Wbsohttp.wav")
        trace.expect(type="message", text="Use HTTP, HTTPS, FTP ou um arquivo local.", speak=False)
        type_text(hwnd, "l")
        trace.expect(type="reading", text=title)
    engine = "WebView2" if webview2 else "ChromeDriver"
    print(f"{engine} tocou Wbcontac e Wbsohttp. L retomou a página em memória depois do endereço recusado.")


def test_access_keys_and_recreated_controls(folder, data, trace_file, webview2):
    with browser_fixture(folder, data, trace_file, "atalhos-de-elo", webview2=webview2,
                         profile="normal") as (hwnd, trace, _):
        title = trace.expect(type="reading", text="Índice de atalhos de elo")
        # Envia à janela o código estendido de Alt+A produzido pelo teclado do DVCS.
        type_text(hwnd, "\x00\x1e")
        trace.expect(type="key", key="001e")
        clicks = trace.expect(type="audio_started", event="access_key")
        trace.expect(type="audio_device", sequence=clicks["sequence"], accepted=True)
        trace.expect(type="audio", event="ok")
        link = trace.expect(type="reading", text="Destino do atalho")
        assert title["item"] != link["item"]

        press(hwnd, 0x0D)
        trace.expect(type="reading", text="Resultado de busca do ensaio")
        type_text(hwnd, "v")
        trace.expect(type="reading", text="Destino do atalho")
        type_text(hwnd, "\x00\x2d")
        trace.expect(type="key", key="002d")
        trace.expect(type="reading", text="Destino do atalho")
        type_text(hwnd, "b")
        first = trace.expect(type="reading", text="Reordenar botões")
        press(hwnd, 0x0D)
        trace.expect(type="snapshot", selected="Reordenar botões")
        selected = trace.expect(type="reading", text="Reordenar botões")
        assert first["item"] != selected["item"]
    engine = "WebView2" if webview2 else "ChromeDriver"
    print(f"{engine}: Alt localizou o elo, Enter abriu o destino e a recriação dos botões preservou a seleção.")


def test_webview_upload(folder, data, trace_file):
    document = data / "arquivo de teste.bin"
    document.write_bytes(WEBVIEW_ATTACHMENT)
    with browser_fixture(folder, data, trace_file, "enviar-webview2") as (hwnd, trace, server):
        enter_upload_path(hwnd, trace, document)
        assert server.received_file == (document.name, WEBVIEW_ATTACHMENT, b"nativo"), server.received_file[:1]
        assert server.received_frame == ""
    with browser_fixture(folder, data, trace_file.with_stem(trace_file.stem + "-quadro"),
                         "envio-em-quadro") as (hwnd, trace, server):
        title = "Quadros para enviar arquivo"
        trace.expect(type="reading", text=title)
        go_to_page_start(hwnd)
        trace.expect(type="reading", text=title)
        for label in ("Primeiro quadro de envio", "Segundo quadro de envio"):
            press(hwnd, 0x27)
            trace.expect(type="reading", kind="frame", text=label)
        press(hwnd, 0x0D)
        trace.expect(type="reading", text="Página de envio incorporada")
        press(hwnd, 0x27)
        trace.expect(type="reading", kind="frame", text="Formulário incorporado")
        press(hwnd, 0x0D)
        enter_upload_path(hwnd, trace, document)
        assert server.received_file == (document.name, WEBVIEW_ATTACHMENT, b"nativo"), server.received_file[:1]
        assert server.received_frame == "1.0", server.received_frame
    print("O WebView2 enviou os bytes originais no documento principal e no quadro interno selecionado.")


def enter_upload_path(hwnd, trace, document):
    trace.expect(type="edit_start")
    press(hwnd, 0x1B)
    trace.expect(type="edit_end", key="1b")
    press(hwnd, 0x0D)
    trace.expect(type="edit_start")
    type_text(hwnd, str(document) + "\r")
    trace.expect(type="field_updated")
    trace.expect(type="reading", text="Enviar documento", kind="button")
    type_text(hwnd, "s")
    trace.expect(type="reading", text="Recebimento confirmado")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portatil", type=Path, default=ROOT / "dist/Webvox")
    parser.add_argument("--instalador", type=Path)
    parser.add_argument("--series", type=int, default=6, help="séries de 24 setas por execução")
    test = parser.add_mutually_exclusive_group()
    test.add_argument("--perfil", action="store_true", help="validar a conservação e o isolamento de uma sessão local")
    test.add_argument("--buscador-webview2", action="store_true", help="validar as duas opções de gravação do Buscador")
    test.add_argument("--autenticacao-webview2", action="store_true", help="validar o pedido de credenciais pelo teclado")
    test.add_argument("--autenticacao-chrome", action="store_true", help="validar credenciais no ChromeDriver pelo teclado")
    test.add_argument("--idiomas-http", action="store_true", help="validar o cabeçalho Accept-Language nos dois motores")
    test.add_argument("--bipe-de-elos", action="store_true", help="validar o bipe do Normal nos dois navegadores")
    test.add_argument("--dialogos-webview2", action="store_true", help="validar os diálogos do modo Google pelo teclado")
    test.add_argument("--quadros-webview2", action="store_true", help="validar os quadros do modo Google pelo teclado")
    test.add_argument("--anexos-webview2", action="store_true", help="validar o recebimento de anexos no modo Google")
    test.add_argument("--fonte-webview2", action="store_true", help="validar a gravação da fonte original no modo Google")
    test.add_argument("--fonte-quadros", action="store_true", help="validar a gravação da fonte de quadros nos dois motores")
    test.add_argument("--avisos-http", action="store_true", help="validar as gravações de erro HTTP nos dois motores")
    test.add_argument("--avisos-protocolo", action="store_true", help="validar os avisos de contato e de protocolo nos dois motores")
    test.add_argument("--atalhos-de-elo", action="store_true", help="validar Alt e a seleção após o DOM recriar controles")
    test.add_argument("--envio-webview2", action="store_true", help="validar o envio de arquivos pelo modo Google")
    test.add_argument("--carregamento-webview2", action="store_true", help="validar os cliques e o teclado durante a carga no modo Google")
    test.add_argument("--leitura-antes-recursos", action="store_true", help="validar a leitura enquanto recursos secundários carregam")
    test.add_argument("--cancelamento-link", action="store_true", help="validar Escape, S e N durante a carga nos dois motores")
    test.add_argument("--perfis-de-leitura", action="store_true", help="validar a leitura nos perfis normal e resumido")
    test.add_argument("--areas-de-texto", action="store_true", help="validar a edição de várias linhas nos dois navegadores")
    test.add_argument("--marcas-de-formulario", action="store_true", help="validar caixas e opções exclusivas nos dois motores")
    test.add_argument("--midia", action="store_true", help="validar os atalhos de mídia nos dois motores")
    test.add_argument("--liane", action="store_true", help="validar a leitura contínua e o corte da Liane nos dois motores")
    options = parser.parse_args()
    if options.series < 1:
        parser.error("Informe pelo menos uma série de setas.")
    research = ROOT / "pesquisa"
    with TemporaryDirectory(dir=research, prefix="execucao-exe-", ignore_cleanup_errors=True) as directory:
        data = Path(directory)
        mode = install(options.instalador.resolve(), data / "Webvox instalado") if options.instalador else (
            nullcontext(options.portatil.resolve())
        )
        with mode as folder:
            if options.perfil:
                test_profile(folder, data)
            elif options.buscador_webview2:
                label = "instalador" if options.instalador else "portatil"
                test_webview_batch(folder, data, research / f"buscador-webview2-{label}.jsonl")
            elif options.autenticacao_webview2 or options.autenticacao_chrome:
                label = "instalador" if options.instalador else "portatil"
                engine = "webview2" if options.autenticacao_webview2 else "chrome"
                test_authentication(folder, data, research / f"autenticacao-{engine}-{label}.jsonl", options.autenticacao_webview2)
            elif options.idiomas_http:
                test_request_language(folder, data)
            elif options.bipe_de_elos:
                label = "instalador" if options.instalador else "portatil"
                for engine, webview2 in (("webview2", True), ("chrome", False)):
                    engine_data = data / engine
                    engine_data.mkdir()
                    test_link_beep(folder, engine_data, research / f"bipe-elos-{label}-{engine}.jsonl", webview2)
            elif options.dialogos_webview2:
                label = "instalador" if options.instalador else "portatil"
                test_webview_dialogs(folder, data, research / f"dialogos-webview2-{label}.jsonl")
            elif options.quadros_webview2:
                label = "instalador" if options.instalador else "portatil"
                test_webview_frames(folder, data, research / f"quadros-webview2-{label}.jsonl")
            elif options.anexos_webview2:
                label = "instalador" if options.instalador else "portatil"
                test_webview_downloads(folder, data, research / f"anexos-webview2-{label}.jsonl")
            elif options.fonte_webview2:
                label = "instalador" if options.instalador else "portatil"
                test_webview_source(folder, data, research / f"fonte-webview2-{label}.jsonl")
            elif options.fonte_quadros:
                label = "instalador" if options.instalador else "portatil"
                for name, webview2 in (("chrome", False), ("webview2", True)):
                    engine_data = data / name
                    engine_data.mkdir()
                    test_frame_source(folder, engine_data, research / f"fonte-quadros-{label}-{name}.jsonl", webview2)
            elif options.avisos_http:
                label = "instalador" if options.instalador else "portatil"
                for name, webview2 in (("chrome", False), ("webview2", True)):
                    test_http_notices(folder, data, research / f"avisos-http-{label}-{name}.jsonl", webview2)
            elif options.avisos_protocolo:
                label = "instalador" if options.instalador else "portatil"
                for name, webview2 in (("chrome", False), ("webview2", True)):
                    test_protocol_notices(folder, data, research / f"avisos-protocolo-{label}-{name}.jsonl", webview2)
            elif options.atalhos_de_elo:
                label = "instalador" if options.instalador else "portatil"
                for name, webview2 in (("chrome", False), ("webview2", True)):
                    test_access_keys_and_recreated_controls(folder, data, research / f"atalhos-de-elo-{label}-{name}.jsonl",
                                                            webview2)
            elif options.envio_webview2:
                label = "instalador" if options.instalador else "portatil"
                test_webview_upload(folder, data, research / f"envio-webview2-{label}.jsonl")
            elif options.carregamento_webview2:
                label = "instalador" if options.instalador else "portatil"
                trace_file = research / f"carregamento-webview2-{label}.jsonl"
                with browser_fixture(folder, data, trace_file, "elos-lentos?documento") as fixture:
                    exercise_slow_link(*fixture)
            elif options.leitura_antes_recursos:
                label = "instalador" if options.instalador else "portatil"
                for name, webview2 in (("chrome", False), ("webview2", True)):
                    test_reading_while_resources_load(folder, data, research / f"leitura-antes-recursos-{label}-{name}.jsonl", webview2)
            elif options.cancelamento_link:
                label = "instalador" if options.instalador else "portatil"
                for name, webview2 in (("chrome", False), ("webview2", True)):
                    for path, keep in (("elos-lentos?documento", False), ("elos-lentos", False),
                                       ("elos-lentos?documento", True)):
                        path_mode = "continuar" if keep else "documento" if "?" in path else "recurso"
                        trace_file = research / f"cancelamento-{label}-{name}-{path_mode}.jsonl"
                        with browser_fixture(folder, data, trace_file, path, webview2=webview2) as fixture:
                            exercise_cancelled_link(*fixture, keep_loading=keep)
                    print(f"{name}: cancelamento antes e depois da chegada do documento e continuação pelo teclado.")
            elif options.perfis_de_leitura:
                label = "instalador" if options.instalador else "portatil"
                test_reading_profiles(folder, data, research / f"perfis-de-leitura-{label}.jsonl")
            elif options.marcas_de_formulario:
                label = "instalador" if options.instalador else "portatil"
                for name, webview2 in (("chrome", False), ("webview2", True)):
                    engine_data = data / name
                    engine_data.mkdir()
                    test_form_toggles(folder, engine_data, research / f"marcas-{label}-{name}.jsonl", webview2)
            elif options.liane:
                label = "instalador" if options.instalador else "portatil"
                for name, webview2 in (("chrome", False), ("webview2", True)):
                    test_interruptible_liane(folder, data, research / f"liane-{label}-{name}.jsonl", webview2)
                    test_liane_abandons_pending_phrase(folder, data, research / f"liane-pendente-{label}-{name}.jsonl",
                                                      webview2)
                    test_liane_arrows(folder, data, research / f"liane-setas-{label}-{name}.jsonl", webview2)
                    test_liane_reads_entire_paragraph(folder, data, research / f"liane-continuada-{label}-{name}.jsonl",
                                                      webview2)
            elif options.midia:
                label = "instalador" if options.instalador else "portatil"
                for name, webview2 in (("chrome", False), ("webview2", True)):
                    engine_data = data / name
                    engine_data.mkdir()
                    test_media(folder, engine_data, research / f"midia-{label}-{name}.jsonl", webview2)
            elif options.areas_de_texto:
                label = "instalador" if options.instalador else "portatil"
                for name, webview2 in (("chrome", False), ("webview2", True)):
                    test_textarea(folder, data, research / f"textarea-{label}-{name}.jsonl", webview2)
            else:
                label = "instalador" if options.instalador else "portatil"
                test_launch(folder, data, research / f"executavel-{label}.jsonl", options.series)


if __name__ == "__main__":
    main()
