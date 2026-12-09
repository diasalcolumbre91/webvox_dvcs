"""Servidor FTP passivo de teste, restrito à própria máquina."""

from contextlib import contextmanager
from socket import create_server
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Thread


FILE = b"Arquivo de teste do Webvox.\x00\xff\r\n"
DIRECTORY = b"-rw-r--r-- 1 test test 30 Dec 7 teste.bin\r\n"


class FtpHandler(StreamRequestHandler):
    def reply(self, message):
        self.wfile.write((message + "\r\n").encode("ascii"))

    def handle(self):
        self.request.settimeout(5)
        self.reply("220 Webvox FTP")
        replies = {"USER": "331 Senha", "PASS": "230 OK", "TYPE": "200 OK", "CWD": "250 OK"}
        data_channel = None
        try:
            for line in self.rfile:
                command, _, argument = line.decode("utf-8").rstrip().partition(" ")
                if command in replies:
                    self.reply(replies[command])
                elif command == "PASV":
                    data_channel = create_server(("127.0.0.1", 0))
                    data_channel.settimeout(5)
                    high, low = divmod(data_channel.getsockname()[1], 256)
                    self.reply(f"227 Passive (127,0,0,1,{high},{low})")
                elif command == "LIST" or (command == "RETR" and argument == "/teste.bin"):
                    self.reply("150 Abrindo dados")
                    with data_channel.accept()[0] as connection:
                        connection.sendall(DIRECTORY if command == "LIST" else FILE)
                    data_channel.close()
                    data_channel = None
                    self.reply("226 Completo")
                else:
                    self.reply("550 Indisponivel")
        except (OSError, TimeoutError):
            pass
        finally:
            if data_channel is not None:
                data_channel.close()


@contextmanager
def ftp_server():
    with ThreadingTCPServer(("127.0.0.1", 0), FtpHandler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"ftp://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            thread.join()
