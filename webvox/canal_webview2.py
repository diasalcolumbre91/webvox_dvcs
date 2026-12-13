"""Canal privado entre o Webvox e o conector x86 do WebView2."""

from contextlib import suppress
import json
from pathlib import Path
from queue import Empty, SimpleQueue
import subprocess
from threading import Lock, Thread
from time import monotonic, sleep

from transporte import BrowserError


def timed_out():
    return BrowserError("Tempo de resposta do WebView2 excedido.", "transport timeout")


def decode_response(line):
    if len(line) < 65536:
        return json.loads(line)
    # O decodificador em C pode manter o GIL durante todo um mapa grande.
    # Ceda o interpretador à janela entre lotes pequenos de objetos.
    count = 0

    def decoded(value):
        nonlocal count
        count += 1
        if count % 192 == 0:
            # No Windows, Sleep(0) pode retomar a mesma thread enquanto a
            # janela aguarda o GIL. Um prazo positivo dá passagem ao teclado.
            sleep(0.00005)
        return value

    return json.loads(line, object_hook=decoded)


class WebViewProcess:
    """Um comando por vez, com um único prazo para fila, escrita e resposta."""

    def __init__(self, executable, profile):
        self.process = subprocess.Popen(
            [str(Path(executable).resolve()), str(Path(profile).resolve())],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.lock = Lock()
        self.responses = SimpleQueue()
        self.outgoing = SimpleQueue()
        self.request_id = 0
        self.reader = Thread(target=self._read, name="webvox-webview2-stdout", daemon=True)
        self.writer = Thread(target=self._write, name="webvox-webview2-stdin", daemon=True)
        self.reader.start()
        self.writer.start()

    def _read(self):
        try:
            with self.process.stdout as stream, suppress(OSError, UnicodeError):
                for line in stream:
                    self.responses.put(line)
        finally:
            self.responses.put(None)

    def _write(self):
        # Um script pode ser maior que o buffer do pipe. WriteFile pode esperar
        # o conector ler a linha anterior, inclusive quando ele não responde.
        try:
            with self.process.stdin as stream:
                while (entry := self.outgoing.get()) is not None:
                    deadline, line = entry
                    if monotonic() < deadline:
                        stream.write(line)
                        stream.flush()
        except (OSError, ValueError):
            self.responses.put(None)

    def request(self, method, *, timeout=25, **parameters):
        deadline = monotonic() + timeout
        if not self.lock.acquire(timeout=max(0, timeout)):
            raise timed_out()
        try:
            if self.process.poll() is not None or self.process.stdin.closed:
                raise BrowserError("A comunicação com o WebView2 foi encerrada.", "transport closed")
            self.request_id += 1
            message = {"id": self.request_id, "method": method, **parameters}
            self.outgoing.put((deadline, json.dumps(message, ensure_ascii=False) + "\n"))
            return self._receive(deadline)
        finally:
            self.lock.release()

    def _receive(self, deadline):
        while (remaining := deadline - monotonic()) > 0:
            try:
                line = self.responses.get(timeout=remaining)
            except Empty:
                break
            if line is None:
                self.responses.put(None)
                raise BrowserError("O WebView2 foi encerrado.", "transport closed")
            try:
                response = decode_response(line)
                response_id = response["id"]
                if type(response_id) is int and response_id < self.request_id:
                    continue
                if type(response_id) is not int or response_id != self.request_id:
                    raise ValueError
                if "error" in response:
                    error = response["error"]
                    raise BrowserError(error["message"], error["code"])
                return response["result"]
            except (ValueError, KeyError, TypeError) as error:
                raise BrowserError("O WebView2 retornou uma resposta inválida.", "invalid response") from error
        raise timed_out()

    def close(self):
        # Fechar stdin sinaliza EOF. Se houver uma escrita ou leitura presa,
        # encerre apenas o conector desta sessão antes de esperar as threads.
        self.outgoing.put(None)
        if self.process.poll() is None:
            try:
                self.process.wait(timeout=0.4)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                self.process.wait(timeout=5)
        self.reader.join(timeout=1)
        self.writer.join(timeout=1)


class WebViewConnection:
    """Recria o conector com o mesmo perfil. Nunca repete um comando recebido."""

    def __init__(self, create, options):
        self._create = create
        self._options = options
        self._lock = Lock()
        self._closed = False
        self.generation = 0
        self._host = None
        self.connect()

    def connect(self):
        with self._lock:
            if self._closed:
                raise BrowserError("A sessão do WebView2 foi encerrada.", "transport closed")
            self._disconnect()
            try:
                host = self._create()
            except OSError as error:
                raise BrowserError("Não foi possível iniciar o conector do WebView2.", "transport closed") from error
            self._host = host
        try:
            result = host.request("init", **self._options)
            version = result["version"]
        except (KeyError, TypeError, BrowserError, OSError) as error:
            with self._lock:
                if self._host is host:
                    self._disconnect()
            if isinstance(error, BrowserError):
                raise
            if isinstance(error, OSError):
                raise BrowserError("A comunicação com o WebView2 falhou.", "transport closed") from error
            raise BrowserError("O WebView2 não informou sua versão.", "invalid response") from error
        with self._lock:
            if self._host is not host:
                raise BrowserError("O WebView2 foi encerrado.", "transport closed")
            self.version = version
            self.generation += 1

    @property
    def process(self):
        return self._host.process

    @property
    def connected(self):
        return self._host is not None

    def request(self, method, **options):
        host = self._host
        if self._closed or host is None:
            raise BrowserError("O WebView2 foi encerrado.", "transport closed")
        return host.request(method, **options)

    def close(self):
        with self._lock:
            self._closed = True
            self._disconnect()

    def disconnect(self):
        with self._lock:
            self._disconnect()

    def _disconnect(self):
        host, self._host = self._host, None
        if host is not None:
            host.close()
