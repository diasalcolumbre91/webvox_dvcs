"""Corpos de respostas retidos pelo ChromeDriver na sessão WebDriver BiDi."""

from base64 import b64decode
from contextlib import suppress
import json
from pathlib import Path
import sys
from urllib.parse import quote, urlsplit

from transporte import BrowserError


ROOT = Path(getattr(__loader__, "archive", __file__)).resolve().parent
WHEEL = ROOT / "vendor/websocket_client-1.9.2-py3-none-any.whl"
LOOPBACK = ["localhost", "127.0.0.1", "::1"]
sys.path.insert(0, str(WHEEL))
try:
    from websocket import WebSocketException, create_connection
finally:
    sys.path.pop(0)


class ChromeResponses:
    def __init__(self, endpoint):
        address = urlsplit(endpoint)
        if address.scheme != "ws" or address.hostname not in LOOPBACK or address.username is not None:
            raise BrowserError("O ChromeDriver não informou um endereço BiDi local.")
        try:
            self.socket = create_connection(endpoint, timeout=4, suppress_origin=True, http_no_proxy=LOOPBACK)
        except (OSError, WebSocketException) as error:
            raise BrowserError("Não foi possível iniciar a captura de respostas do Chrome.") from error
        self.sequence = 0
        try:
            self.collector = self.command("network.addDataCollector",
                                          dataTypes=["response"], maxEncodedDataSize=8 * 1024 * 1024)["collector"]
        except (BrowserError, KeyError):
            self.close()
            raise BrowserError("A captura de respostas não está disponível neste ChromeDriver.") from None

    def command(self, method, **parameters):
        self.sequence += 1
        request = {"id": self.sequence, "method": method, "params": parameters}
        try:
            self.socket.send(json.dumps(request))
            while True:
                reply = json.loads(self.socket.recv())
                if reply.get("id") == self.sequence:
                    break
        except (OSError, ValueError, WebSocketException) as error:
            raise BrowserError("A comunicação BiDi com o ChromeDriver falhou.") from error
        if reply.get("type") != "success":
            raise BrowserError(reply.get("message", "O ChromeDriver recusou o comando BiDi."))
        return reply["result"]

    def body(self, loader):
        data = self.command("network.getData", collector=self.collector, request=loader, dataType="response")
        try:
            value = data["bytes"]
            if value["type"] == "base64":
                return b64decode(value["value"], validate=True)
            if value["type"] == "string":
                return value["value"].encode("utf-8")
        except (KeyError, ValueError) as error:
            raise BrowserError("O ChromeDriver devolveu uma resposta de formato inválido.") from error
        raise BrowserError("O ChromeDriver devolveu uma resposta de formato desconhecido.")

    def set_language(self, accept_language):
        self.command("network.setExtraHeaders",
                     headers=[{"name": "Accept-Language", "value": {"type": "string", "value": accept_language}}])

    def close(self):
        with suppress(OSError, WebSocketException):
            self.socket.close(timeout=0)


def devtools_address(address):
    value = urlsplit(f"ws://{address}")
    if value.hostname not in LOOPBACK or value.username is not None or value.port is None:
        raise ValueError
    host = "[::1]" if value.hostname == "::1" else "127.0.0.1"
    return f"{host}:{value.port}"


def stop_chrome_loading(address, target):
    """Interrompe o carregamento mesmo enquanto o ChromeDriver espera pela resposta da página."""
    try:
        url = f"ws://{devtools_address(address)}/devtools/page/{quote(target, safe='')}"
        socket = create_connection(url, timeout=2, suppress_origin=True, http_no_proxy=LOOPBACK)
        try:
            socket.send('{"id":1,"method":"Page.stopLoading"}')
            reply = json.loads(socket.recv())
            if reply.get("id") != 1 or "result" not in reply:
                raise ValueError
        finally:
            socket.close(timeout=0)
    except (OSError, ValueError, WebSocketException) as error:
        raise BrowserError("O Chrome não confirmou o cancelamento do carregamento.") from error
