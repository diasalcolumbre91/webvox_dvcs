"""Processo ChromeDriver e transporte WebDriver HTTP em loopback."""

from concurrent.interpreters import ExecutionFailed, create
import json
from pathlib import Path
import queue
import re
import shutil
import subprocess
import threading
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


BROWSER_PROMPTS = {"unexpected alert open", "authentication required"}


class BrowserError(RuntimeError):
    def __init__(self, message, code=""):
        super().__init__(message)
        self.code = code


def driver_binary(executable):
    executable = executable or shutil.which("chromedriver")
    if not executable:
        raise BrowserError("ChromeDriver ausente. Indique seu caminho com --driver ou abra o Webvox no modo padrão.")
    binary = Path(executable).resolve()
    shim = binary.with_suffix(".shim")
    if shim.is_file():
        match = re.search(r'^path\s*=\s*"?([^"\r\n]+)"?', shim.read_text(encoding="utf-8"), re.M)
        if match:
            return Path(match[1])
    return binary


def decode_download_log(payload):
    import json

    events = []
    for entry in json.loads(payload)["value"]:
        raw = entry["message"]
        if not ('"Network.responseReceived"' in raw or '"Page.downloadWillBegin"' in raw
                or '"Page.downloadProgress"' in raw):
            continue
        message = json.loads(raw)["message"]
        method, data = message["method"], message.get("params", {})
        if method == "Network.responseReceived":
            response = data["response"]
            mime = next((value for name, value in response.get("headers", {}).items()
                         if name.lower() == "content-type"), response["mimeType"])
            events.append((method, response["url"], mime))
        elif method == "Page.downloadWillBegin":
            events.append((method, data["url"], data["guid"], data["suggestedFilename"]))
        elif method == "Page.downloadProgress" and data["state"] == "inProgress":
            events.append((method, data["guid"], "inProgress", int(data.get("receivedBytes", 0)),
                           int(data.get("totalBytes", 0))))
        elif method == "Page.downloadProgress" and data["state"] in {"completed", "canceled"}:
            events.append((method, data["guid"], data["state"]))
    return tuple(events)


class WebDriverProcess:
    def __init__(self, executable):
        self.download_decoder = None
        self.http = build_opener(ProxyHandler({}))
        # O próprio ChromeDriver escolhe a porta e aceita apenas conexões locais.
        self.process = subprocess.Popen(
            [str(driver_binary(executable)), "--port=0"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
        )
        ports = queue.Queue()
        self.reader = threading.Thread(target=self._read_port, args=(ports,), daemon=True)
        self.reader.start()
        try:
            port = ports.get(timeout=12)
        except queue.Empty:
            port = None
        if not port:
            self.close()
            raise BrowserError("ChromeDriver não disponibilizou uma porta local.")
        self.endpoint = f"http://127.0.0.1:{port}"

    def _read_port(self, ports):
        with self.process.stdout as stream:
            for line in stream:
                match = re.search(r"started successfully on port (\d+)", line)
                if match:
                    ports.put(int(match[1]))
            ports.put(None)

    def request(self, method, path, data=None, timeout=25, *, decode_downloads=False):
        body = json.dumps(data).encode("utf-8") if data is not None else None
        req = Request(self.endpoint + path, data=body, method=method,
                      headers={"Content-Type": "application/json; charset=utf-8"})
        try:
            with self.http.open(req, timeout=timeout) as response:
                if decode_downloads:
                    if self.download_decoder is None:
                        self.download_decoder = create()
                    return self.download_decoder.call(decode_download_log, response.read())
                return json.load(response)["value"]
        except ExecutionFailed as error:
            raise BrowserError("O ChromeDriver devolveu eventos de transferência inválidos.", "invalid response") from error
        except HTTPError as error:
            with error:
                value = json.load(error)["value"]
            lines = (value.get("message") or "Falha no ChromeDriver.").splitlines()
            message = lines[0] if lines else "Falha no ChromeDriver."
            raise BrowserError(message, value.get("error", "")) from error
        except TimeoutError as error:
            raise BrowserError(f"Tempo de resposta do ChromeDriver excedido: {error}", "transport timeout") from error
        except URLError as error:
            raise BrowserError(f"Falha na comunicação com ChromeDriver: {error}") from error

    def close(self):
        if self.download_decoder is not None:
            self.download_decoder.close()
            self.download_decoder = None
        if self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=5)
        self.reader.join(timeout=1)
