"""Pedidos de autenticação HTTP da navegação Chromium."""

from concurrent.futures import Future
from contextlib import contextmanager, suppress
from dataclasses import dataclass
import json
from threading import Condition, Thread
from time import monotonic
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener

from respostas_chrome import devtools_address, WebSocketException, create_connection, LOOPBACK
from transporte import BrowserError


AUTHENTICATION_TIMEOUT = 300


@dataclass(frozen=True)
class Challenge:
    session: str
    request: str
    frame: str
    origin: str
    source: str
    rejected: bool


class ChromeAuthentication:
    def __init__(self, debugger, tab):
        self.changed = Condition()
        self.replies = {}
        self.challenges = {}
        self.attempts = {}
        self.sequence = 0
        self.closed = False
        self.initial_tab = tab
        self.transfer = None
        self.ready = Future()
        self.socket = self.connect(debugger)
        self.reader = Thread(target=self.read, name="webvox-autenticacao-chrome", daemon=True)
        self.reader.start()
        try:
            self.send("Target.setAutoAttach", track=True, autoAttach=True, waitForDebuggerOnStart=True, flatten=True,
                      filter=[{"type": "page"}, {"exclude": True}]).result(timeout=4)
            self.ready.result(timeout=4)
        except (BrowserError, TimeoutError):
            self.close()
            raise BrowserError("O Chrome não preparou a autenticação HTTP.") from None

    @staticmethod
    def connect(debugger):
        try:
            address = devtools_address(debugger)
            client = build_opener(ProxyHandler({}))
            with client.open(f"http://{address}/json/version", timeout=2) as response:
                websocket = urlsplit(json.load(response)["webSocketDebuggerUrl"])
            if (websocket.scheme != "ws" or websocket.hostname not in LOOPBACK or websocket.username is not None or
                    websocket.netloc != address or not websocket.path.startswith("/devtools/browser/")):
                raise ValueError
            socket = create_connection(websocket.geturl(), timeout=2, suppress_origin=True, http_no_proxy=LOOPBACK)
            socket.settimeout(None)
            return socket
        except (KeyError, ValueError, OSError, WebSocketException) as error:
            raise BrowserError("Não foi possível iniciar a autenticação HTTP do Chrome.") from error

    def send(self, method, *, session=None, track=False, **params):
        promise = Future() if track else None
        with self.changed:
            if self.closed:
                raise BrowserError("O canal de autenticação do Chrome foi encerrado.")
            self.sequence += 1
            message = {"id": self.sequence, "method": method, "params": params}
            if session is not None:
                message["sessionId"] = session
            if promise is not None:
                self.replies[self.sequence] = promise
        try:
            self.socket.send(json.dumps(message))
        except (OSError, WebSocketException) as error:
            self.disconnect()
            raise BrowserError("O Chrome não recebeu a resposta de autenticação.") from error
        return promise

    def read(self):
        try:
            while raw := self.socket.recv():
                message = json.loads(raw)
                if "id" in message:
                    with self.changed:
                        reply = self.replies.pop(message["id"], None)
                    if reply is not None:
                        if "error" in message:
                            reply.set_exception(BrowserError("O Chrome recusou o comando de autenticação."))
                        else:
                            reply.set_result(message["result"])
                else:
                    self.handle_event(message.get("sessionId"), message["method"], message["params"])
        except (BrowserError, KeyError, OSError, ValueError, WebSocketException):
            pass
        finally:
            self.disconnect()

    def handle_event(self, session, method, params):
        if method.startswith("Network."):
            if (tracker := self.transfer) is not None:
                tracker.receive(method, params)
        elif method == "Target.attachedToTarget":
            self.attach(params["sessionId"], params["targetInfo"]["targetId"])
        elif method == "Target.detachedFromTarget":
            self.detach(params["sessionId"])
        elif method == "Fetch.requestPaused":
            request_id = params["requestId"]
            with self.changed:
                self.attempts.pop((session, params["frameId"]), None)
            self.send("Fetch.continueRequest", session=session, requestId=request_id)
        elif method == "Fetch.authRequired":
            challenge = params["authChallenge"]
            request = params["requestId"]
            frame = params["frameId"]
            key = session, request
            with self.changed:
                self.challenges[key] = Challenge(session, request, frame, challenge["origin"], challenge["source"],
                                                self.attempts.get((session, frame)) == request)
                self.changed.notify_all()

    def attach(self, session, target):
        def finish(result):
            error = result.exception()
            try:
                if error is None:
                    self.send("Target.setAutoAttach", session=session, autoAttach=True, waitForDebuggerOnStart=True,
                              flatten=True, filter=[{"type": "iframe"}, {"exclude": True}])
                self.send("Runtime.runIfWaitingForDebugger", session=session)
            except BrowserError as failure:
                error = failure
            if target == self.initial_tab and not self.ready.done():
                if error is None:
                    self.ready.set_result(None)
                else:
                    self.ready.set_exception(error)

        self.send("Network.enable", session=session)
        self.send("Fetch.enable", session=session, track=True, handleAuthRequests=True,
                  patterns=[{"resourceType": "Document"}]).add_done_callback(finish)

    def detach(self, session):
        with self.changed:
            self.challenges = {key: value for key, value in self.challenges.items() if key[0] != session}
            self.attempts = {key: value for key, value in self.attempts.items() if key[0] != session}
            self.changed.notify_all()

    @contextmanager
    def navigation_deadline(self, stop, seconds=15):
        finished = False
        expired = False

        def watch():
            nonlocal expired
            deadline = monotonic() + seconds
            with self.changed:
                while not (finished or self.closed):
                    if self.challenges:
                        self.changed.wait_for(lambda: finished or self.closed or not self.challenges)
                        deadline = monotonic() + seconds
                        continue
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        expired = True
                        break
                    self.changed.wait(remaining)
            if expired:
                with suppress(BrowserError):
                    stop()

        watcher = Thread(target=watch, name="webvox-prazo-chrome", daemon=True)
        watcher.start()
        try:
            yield
        finally:
            with self.changed:
                finished = True
                self.changed.notify_all()
            watcher.join()
        if expired:
            raise BrowserError("O Chrome não concluiu o carregamento a tempo.", "timeout")

    def waiting(self):
        with self.changed:
            return bool(self.challenges)

    def describe(self):
        with self.changed:
            pair = next(iter(self.challenges.items()), None)
        if pair is None:
            raise BrowserError("O Chrome não está aguardando credenciais.", "no such authentication")
        key, challenge = pair
        return {"id": key, "origin": challenge.origin, "proxy": challenge.source == "Proxy",
                "rejected": challenge.rejected}

    def answer(self, key, username=None, password=None):
        with self.changed:
            request = self.challenges.pop(key, None)
            if username and request is not None:
                self.attempts[request.session, request.frame] = request.request
            self.changed.notify_all()
        if request is None:
            raise BrowserError("O pedido de autenticação do Chrome mudou.", "no such authentication")
        response = {"response": "CancelAuth"}
        if username:
            response = {"response": "ProvideCredentials", "username": username, "password": password}
        try:
            self.send("Fetch.continueWithAuth", session=request.session, track=True, requestId=request.request,
                      authChallengeResponse=response).result(timeout=4)
        except TimeoutError:
            raise BrowserError("O Chrome não confirmou a resposta de autenticação.") from None

    def disconnect(self):
        with self.changed:
            if self.closed:
                return
            self.closed = True
            replies, self.replies = self.replies, {}
            self.challenges.clear()
            self.attempts.clear()
            self.changed.notify_all()
        for reply in replies.values():
            reply.set_exception(BrowserError("O canal de autenticação do Chrome foi encerrado."))
        with suppress(OSError, WebSocketException):
            self.socket.shutdown()

    def close(self):
        with self.changed:
            pending = tuple(self.challenges)
        for key in pending:
            with suppress(BrowserError):
                self.answer(key)
        self.disconnect()
        self.reader.join(timeout=2)
