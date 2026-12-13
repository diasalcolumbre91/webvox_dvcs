"""Mede as linhas executáveis do conector .NET Framework x86 no WebView2 real."""

import argparse
from base64 import b64decode
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree

from empacotar import (
    DOWNLOADS, RESEARCH, ROOT, WEBVIEW2_SDK_SHA256, WEBVIEW2_SDK_VERSION,
    compile_google_host, download_verified, unpack,
)
from validar_executavel import (
    EMBEDDED_SOURCE, browser_fixture, search_provider,
    test_access_keys_and_recreated_controls, test_authentication, test_form_toggles, test_frame_source, test_http_notices,
    test_media, test_reading_while_resources_load, test_request_language, test_webview_batch, test_webview_dialogs,
    test_webview_downloads, test_webview_frames, test_webview_source, test_webview_upload,
)
from windows_gui import wait_for
from validar_janela_webview2 import exercise_hidden_window
from validar_recuperacao_webview2 import process_failure

sys.path.insert(0, str(ROOT))
from transporte import BrowserError
from webview2 import WebViewProcess


OPENCOVER_VERSION = "4.7.1221"
OPENCOVER_SHA256 = "df7ef69d6aacba567d5c5d602ac2097841f3ed5fc9633ecf4699267458a98aa8"
OPENCOVER = RESEARCH / "testdeps-opencover" / "OpenCover.Console.exe"
SOURCES = {"GoogleWebView.cs", "WebViewWindow.cs", "WebViewAuthentication.cs", "WebViewFrameProtocol.cs"}
MINIMUM = 90


def exercise_protocol_recovery(folder, workspace):
    executable = folder / "navegador/google/GoogleWebView.exe"
    assert subprocess.run([executable, "perfil-relativo"], timeout=5).returncode == 2
    client = WebViewProcess(executable, workspace / "perfil-protocolo")
    expect = TestCase()

    def failure(code, method, **params):
        with expect.assertRaises(BrowserError) as context:
            client.request(method, **params)
        assert context.exception.code == code

    def opened_prompt():
        try:
            return client.request("alert")
        except BrowserError as error:
            if error.code != "no such alert":
                raise
            return None

    try:
        failure("not initialized", "state")
        client.process.stdin.write("{\n")
        client.process.stdin.flush()
        assert json.loads(client.responses.get(timeout=5))["error"]["code"] == "invalid request"
        failure("invalid request", "")
        failure("invalid argument", "init", downloadDirectory="diretorio-relativo")
        downloads = workspace / "downloads-protocolo"
        downloads.mkdir()
        session = client.request("init", downloadDirectory=str(downloads))
        assert client.request("init")["version"] == session["version"]
        assert client.request("back")["url"] == session["state"]["url"]
        failure("unknown command", "inexistent")
        for name in ("show", "focus"):
            failure("unknown command", name)
        failure("invalid argument", "navigate", url="unsupported://webvox")
        failure("invalid argument", "execute", script=" ")
        failure("invalid request", "snapshot", parameters=[])
        assert client.request("snapshot", script="(function(n) { return n + 1; })", parameters=[1]) == 2
        assert client.request("snapshot", parameters=[2]) == 3
        failure("javascript error", "execute", script="throw new Error('erro local de teste')", followNewWindow=True)
        failure("javascript error", "media", script="throw new Error('erro local de mídia')")
        failure("source unavailable", "originalSource")
        failure("source changed", "originalSource", url="https://example.invalid/")
        failure("no such frame", "state", frameId=65535)
        failure("invalid argument", "frame", index=-1)
        failure("no such frame", "frame", index=0)
        failure("no such authentication", "authentication")
        failure("no such alert", "alert")
        failure("invalid argument", "selectFile", filePath="arquivo-relativo")
        sample = workspace / "amostra.txt"
        sample.write_text("Teste", encoding="utf-8")
        failure("invalid argument", "selectFile", filePath=str(sample))
        failure("stale element reference", "selectFile", filePath=str(sample), node=1, documentId="documento-anterior")
        with search_provider() as server:
            page = f"http://127.0.0.1:{server.server_port}/busca"
            first = client.request("navigate", url=page)
            same_address = client.request("navigate", url=page)
            reloaded = client.request("reload")
            assert first["url"] == same_address["url"] == reloaded["url"] == page
            assert len({item["navigationId"] for item in (first, same_address, reloaded)}) == 3
            client.request("execute", script="window.frameTicks=0; requestAnimationFrame(() => frameTicks++)")
            wait_for(lambda: client.request("execute", observing=True,
                                           script="!document.hidden && !document.hasFocus() && frameTicks > 0"))
            assert client.request("state", sinceRevision=client.request("state")["revision"])["url"] == page
            failure("timeout", "execute", observing=True,
                    script="(() => { const end = performance.now() + 1300; while (performance.now() < end) {} })()")
            assert client.request("execute", script="42") == 42
            # O segundo comando excede o buffer do pipe com o conector ainda
            # ocupado no primeiro. Os dois resultados atrasados devem ser ignorados.
            failure("transport timeout", "execute", timeout=0.30,
                    script="(() => { const end = performance.now() + 7200; while (performance.now() < end) {} })()")
            start = monotonic()
            failure("transport timeout", "execute", timeout=0.45, script=" " * 16384 + "10")
            elapsed = monotonic() - start
            assert 0.38 < elapsed < 0.95
            assert client.request("execute", timeout=10, script="42") == 42
            print(f"Canal ocupado. Prazo de 450 ms atendido em {elapsed * 1000:.1f} ms e próxima resposta correta.")
            origin = f"http://127.0.0.1:{server.server_port}"
            client.request("navigate", url=origin + "/auth/cancelar")
            wait_for(lambda: client.request("state")["status"] == 401, timeout=5)
            assert server.authentication_attempts and all(value is None for _, value in server.authentication_attempts)
            assert client.request("stop") is None
            client.request("navigate", url=origin + "/fontes-quadros")
            inline_frame = client.request("frame", index=2)
            source = client.request("originalSource", frameId=inline_frame, url="about:srcdoc")
            assert b64decode(source["body"]).decode("utf-8") == EMBEDDED_SOURCE
            failure("source changed", "originalSource", frameId=inline_frame, url=page)
            failure("invalid argument", "execute", frameId=inline_frame, script=" ")
            failure("stale element reference", "selectFile", frameId=inline_frame, filePath=str(sample),
                    node=1, documentId="documento-anterior")
            client.request("execute", script="document.querySelector('iframe[srcdoc]').remove()")
            wait_for(lambda: client.request("execute", script="frames.length") == 2)
            failure("no such frame", "state", frameId=inline_frame)
            client.request("execute", script="document.body.append(document.createElement('iframe'))")
            blank = client.request("frame", index=2)
            failure("source unavailable", "originalSource", frameId=blank)
            previous = client.request("back", frameId=blank)
            assert previous["url"] == origin + "/auth/cancelar", previous
            client.request("navigate", url=page)
            client.request("execute", script="setTimeout(() => document.title = prompt('Confirmação', 'Valor original'), 100); null")
            assert wait_for(opened_prompt) == "Confirmação"
            client.request("acceptAlert")
            assert client.request("execute", script="document.title") == "Valor original"
            client.request("execute", script="""{
                const frame = document.createElement('iframe');
                frame.srcdoc = '<title>Documento acima do limite</title><p>' + 'a'.repeat(16 * 1024 * 1024);
                document.body.append(frame);
            }""")
            oversized = client.request("frame", index=0)
            wait_for(lambda: client.request("execute", script="document.title", frameId=oversized) == "Documento acima do limite")
            failure("source unavailable", "originalSource", frameId=oversized, url="about:srcdoc")
            downloads.rmdir()
            try:
                client.request("execute", script="""{
                    const link = document.createElement('a');
                    link.href = '/anexo-lento';
                    link.download = 'anexo.bin';
                    document.body.append(link);
                    link.click();
                }""")
                assert server.attachment_loading.wait(5)
                assert client.request("downloads") == []
            finally:
                server.attachment_release.set()
        client.process.stdin.close()
        assert client.process.wait(5) == 0
    finally:
        client.close()
    with patch.dict(os.environ, {"WEBVIEW2_BROWSER_EXECUTABLE_FOLDER": str(workspace / "runtime-ausente")}):
        client = WebViewProcess(executable, workspace / "perfil-sem-runtime")
    try:
        failure("webview runtime missing", "init")
    finally:
        client.close()
    print("WebView2 recuperou erros de comandos, recarregou a página e manteve a autenticação desativada fora da leitura interativa.")


def exercise_process_recovery(folder, data, trace_file):
    for component in ("renderizador", "navegador"):
        profile = data / component
        profile.mkdir()
        with browser_fixture(folder, profile, profile / trace_file.name, "elos") as (reader, trace, server):
            process_failure(reader, trace, server, profile, component)


def exercise_frame_source_limits(folder, workspace):
    executable = folder / "navegador/google/GoogleWebView.exe"
    client = WebViewProcess(executable, workspace / "perfil-quadros-rotativos")
    expect = TestCase()

    def original(frame, url):
        result = client.request("originalSource", frameId=frame, url=url)
        return b64decode(result["body"])

    def unavailable(frame, url):
        with expect.assertRaises(BrowserError) as error:
            original(frame, url)
        assert error.exception.code == "source unavailable", str(error.exception)

    try:
        with search_provider() as server:
            origin = f"http://127.0.0.1:{server.server_port}"
            first_url = origin + "/fonte-rotativa?numero=primeira"
            oversized_url = origin + "/fonte-grande.html"
            client.request("init")
            client.request("navigate", url=origin + "/fontes-quadros-rotativos")
            first = client.request("frame", index=0)
            oversized = client.request("frame", index=1)
            rotating = client.request("frame", index=2)
            wait_for(lambda: client.request("state", frameId=first)["completed"])
            wait_for(lambda: client.request("state", frameId=oversized)["completed"])
            assert original(first, first_url) == b"<!doctype html><title>Fonte primeira</title>"
            unavailable(oversized, oversized_url)
            assert client.request("execute", frameId=oversized, script="document.title") == "Fonte HTTP acima do limite"

            client.request("execute", frameId=first, script="""
                fetch('/recurso-nao-documento').then(response => response.text())
                    .then(text => document.body.textContent = text); null
            """)
            wait_for(lambda: client.request("execute", frameId=first, script="document.body.textContent") == "Recurso auxiliar")
            assert original(first, first_url) == b"<!doctype html><title>Fonte primeira</title>"

            # A sequência passa pelo limite de 256 respostas do conector.
            client.request("execute", script="""
                const frame = document.getElementById('rotativo');
                let number = 0;
                frame.onload = () => {
                    if (number === 258) {
                        frame.dataset.finished = 'true';
                        return;
                    }
                    frame.src = '/fonte-rotativa?numero=' + ++number;
                };
                frame.src = '/fonte-rotativa?numero=' + ++number;
                null;
            """)
            wait_for(lambda: client.request("execute", script="document.getElementById('rotativo').dataset.finished") == "true",
                     timeout=35)
            unavailable(first, first_url)
            assert client.request("execute", frameId=first, script="document.title") == "Fonte primeira"
            assert original(rotating, origin + "/fonte-rotativa?numero=258") == b"<!doctype html><title>Fonte 258</title>"
    finally:
        client.close()
    print("O WebView2 tratou os limites do arquivo original, preservou a leitura e recuperou a fonte do quadro mais recente.")


def run_cases(folder, workspace):
    exercise_protocol_recovery(folder, workspace)
    exercise_frame_source_limits(folder, workspace)
    cases = (
        test_request_language, test_reading_while_resources_load, test_form_toggles, test_authentication,
        test_webview_dialogs, test_webview_frames, test_webview_downloads, test_webview_source,
        test_frame_source, test_http_notices, test_webview_upload, test_media, test_webview_batch,
        test_access_keys_and_recreated_controls, exercise_hidden_window, exercise_process_recovery,
    )
    engine_argument = {test_reading_while_resources_load, test_form_toggles, test_authentication,
                       test_frame_source, test_http_notices, test_media, test_access_keys_and_recreated_controls}
    def run(test):
        data = workspace / test.__name__
        data.mkdir()
        if test is test_request_language:
            test(folder, data)
        else:
            test(folder, data, data / "eventos.jsonl", *((True,) if test in engine_argument else ()))

    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [pool.submit(run, case) for case in cases]
        for job in jobs:
            job.result()


def read_lines(xml_file):
    lines = defaultdict(dict)
    root = ElementTree.parse(xml_file)
    for module in root.findall(".//Module"):
        files = {file.attrib["uid"]: Path(file.attrib["fullPath"]).name for file in module.findall("./Files/File")}
        for point in module.findall(".//SequencePoint"):
            name = files.get(point.get("fileid"))
            if name in SOURCES:
                line = int(point.attrib["sl"])
                lines[name][line] = lines[name].get(line, False) or int(point.attrib["vc"]) > 0
    if lines.keys() != SOURCES:
        raise RuntimeError(f"Arquivos sem pontos de cobertura no OpenCover: {', '.join(sorted(SOURCES - lines.keys()))}.")
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preparar", action="store_true")
    parser.add_argument("--casos", nargs=2, type=Path, help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.casos:
        run_cases(*options.casos)
        return 0

    if options.preparar and not OPENCOVER.is_file():
        filename = f"opencover.{OPENCOVER_VERSION}.zip"
        release = f"https://github.com/OpenCover/opencover/releases/download/{OPENCOVER_VERSION}"
        with TemporaryDirectory(prefix="webvox-opencover-") as temporary:
            archive = download_verified(f"{release}/{filename}", Path(temporary) / filename, OPENCOVER_SHA256)
            unpack(archive, OPENCOVER.parent)
    if not OPENCOVER.is_file():
        parser.error("OpenCover ausente. Use --preparar para instalar a ferramenta de testes.")

    portable = ROOT / "dist/Webvox"
    if not (portable / "Webvox.exe").is_file():
        parser.error("Gere a edição portátil com instalacao/empacotar-exe.ps1 antes do ensaio.")
    package = f"microsoft.web.webview2.{WEBVIEW2_SDK_VERSION}.nupkg"
    index = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2"
    sdk = download_verified(f"{index}/{WEBVIEW2_SDK_VERSION}/{package}", DOWNLOADS / package, WEBVIEW2_SDK_SHA256)
    with TemporaryDirectory(prefix="webvox-cobertura-webview2-") as temporary:
        work = Path(temporary)
        prototype = work / "Webvox"
        host = prototype / "navegador/google"
        shutil.copytree(portable, prototype, ignore=lambda folder, _: {"google"} if Path(folder) == portable / "navegador" else ())
        compile_google_host(sdk, host, work, symbols=True)
        command = subprocess.list2cmdline(["-u", "-X", "utf8", __file__, "--casos", str(prototype), str(work)])
        report = RESEARCH / "cobertura-webview2.xml"
        report.unlink(missing_ok=True)
        subprocess.run([OPENCOVER, f"-target:{sys.executable}", f"-targetargs:{command}", "-register:Path32",
                        "-filter:+[GoogleWebView]*", f"-output:{report}", "-returntargetcode"], check=True)

    result = {}
    for name, lines in sorted(read_lines(report).items()):
        covered, total = sum(lines.values()), len(lines)
        rate = 100 * covered / total
        result[name] = {"total": total, "cobertas": covered, "percentual": rate,
                        "linhasSemCobertura": sorted(line for line, hit in lines.items() if not hit)}
        print(f"{name}, linhas: {covered}/{total} ({rate:.2f}%).")
    (RESEARCH / "cobertura-webview2.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return int(any(entry["percentual"] <= MINIMUM for entry in result.values()))


if __name__ == "__main__":
    raise SystemExit(main())
