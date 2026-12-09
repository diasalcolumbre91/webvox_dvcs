"""Servidor SMTP sem retransmissão para testes em loopback."""

from contextlib import contextmanager
from queue import Queue
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Thread


class SmtpHandler(StreamRequestHandler):
    def reply(self, line):
        self.wfile.write(line + b"\r\n")

    def handle(self):
        self.request.settimeout(5)
        self.reply(self.server.greeting)
        if not self.server.greeting.startswith(b"220 "):
            return
        data = None
        for line in self.rfile:
            if data is not None:
                if line == b".\r\n":
                    self.server.delivered.put((sender, recipient, b"".join(data)))
                    data = None
                    self.reply(b"250 Recebido")
                else:
                    data.append(line[1:] if line.startswith(b"..") else line)
                continue
            command = line.strip()
            upper = command.upper()
            if upper.startswith((b"EHLO ", b"HELO ")):
                self.reply(b"250 Webvox SMTP test")
            elif upper.startswith(b"MAIL FROM:"):
                sender = command.partition(b":")[2]
                self.reply(b"250 OK")
            elif upper.startswith(b"RCPT TO:"):
                recipient = command.partition(b":")[2]
                self.reply(b"250 OK")
            elif upper == b"DATA":
                data = []
                self.reply(b"354 Mensagem")
            elif upper == b"QUIT":
                self.reply(b"221 Ate logo")
                return
            else:
                self.reply(b"500 Comando invalido")


@contextmanager
def smtp_server(greeting=b"220 Webvox SMTP test"):
    with ThreadingTCPServer(("127.0.0.1", 0), SmtpHandler) as server:
        server.delivered = Queue()
        server.greeting = greeting
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_address[1], server.delivered
        finally:
            server.shutdown()
            thread.join()
