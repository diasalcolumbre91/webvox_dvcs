"""Progresso do documento principal, independente da leitura da página."""

from urllib.parse import unquote, urlsplit


def size_text(size):
    if size >= 65536:
        return f"{(size + 511) // 1024} K"
    return f"{size} bytes"


class PageTransfer:
    def __init__(self, address, clicks):
        parts = urlsplit(address)
        self.name = unquote(parts.path.rsplit("/", 1)[-1]) or parts.hostname
        self.clicks = clicks
        self.counts = (0, None)
        self._last_count = 0
        self._last_click = float("-inf")

    def click_due(self, now):
        received = self.counts[0]
        # Agrupa notificações muito próximas para não cortar o áudio do clique anterior.
        interval = 0.05 if received != self._last_count else 0.35
        if not self.clicks or now - self._last_click < interval:
            return False
        self._last_count = received
        self._last_click = now
        return True

    def report(self):
        received, total = self.counts
        if not total:
            return size_text(received) if received else "0 por cento."
        percent = min(100, received * 100 // total)
        return f"{percent} por cento de {size_text(total)}. {self.name}"


class ChromeTransfer:
    """Filtra eventos de rede da aba em leitura e ignora quadros e sub-recursos."""

    def __init__(self, tab, transfer):
        self.tab = tab
        self.transfer = transfer
        self.request = None
        self.compressed = False

    def receive(self, method, params):
        if method == "Network.responseReceived":
            if params.get("type") != "Document" or params.get("frameId") != self.tab:
                return
            self.request = params["requestId"]
            headers = {k.lower(): v for k, v in params["response"]["headers"].items()}
            size = headers.get("content-length", "")
            self.compressed = bool(headers.get("content-encoding"))
            self.transfer.counts = (0, int(size) if size.isdecimal() and len(size) < 20 else None)
        elif self.request and params.get("requestId") == self.request:
            count, total = self.transfer.counts
            if method == "Network.dataReceived":
                count += params["encodedDataLength" if self.compressed else "dataLength"]
                self.transfer.counts = (count, total)
            elif method == "Network.loadingFinished":
                self.transfer.counts = (total or count, total)
                self.request = None
