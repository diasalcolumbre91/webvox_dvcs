"""Atualização, histórico e cursor da sessão de leitura."""

from dataclasses import dataclass
from concurrent.futures import Future
from time import monotonic

from transporte import BROWSER_PROMPTS, BrowserError

from carregamento import PageTransfer
from leitura import ReadingCursor


@dataclass(frozen=True)
class HistoryEntry:
    entry: str
    document: str
    tab: str
    position: tuple
    frames: tuple
    top_address: str | None = None

    @property
    def location(self):
        return self.document, self.entry, self.frames


@dataclass
class PendingPage:
    future: Future
    mode: str
    origin: HistoryEntry | None
    resume: tuple | None = None
    going_back: bool = False
    transfer: PageTransfer | None = None


def location(page):
    return page["document"], page.get("entry") or page["url"], page.get("frames", ())


def is_nested_frame(frames, ancestor):
    return len(frames) > len(ancestor) and frames[:len(ancestor)] == ancestor


class ReadingSession:
    def __init__(self, browser, trace, worker=None, *, wake=None, interrupts=None):
        self.browser = browser
        self.trace = trace
        self.cursor = ReadingCursor()
        self.history = []
        self.worker = worker
        self.wake = wake
        self.interrupts = interrupts
        self.observation = None
        self.observation_delayed = False
        self.navigation = None
        self.download_started = False
        self.download = None
        self.recovery = None
        self.restored = False

    def _submit(self, operation, *args, **kwargs):
        task = self.worker.submit(operation, *args, **kwargs)
        if self.wake is not None:
            task.add_done_callback(self.wake)
        return task

    def refresh(self, resume=None, observe_navigation=False):
        self.discard_observation()
        return self.apply(self.browser.snapshot(), resume, observe_navigation)

    def observe(self):
        if self.worker is None:
            return self.refresh(observe_navigation=True)
        if self.observation is None:
            version = self.cursor.page.get("version") if self.cursor.page else None
            self.observation = self._submit(self.browser.snapshot, timeout=2, since=version)
        if self.observation.done():
            request, self.observation = self.observation, None
            self.observation_delayed = False
            try:
                page = request.result()
                return self.apply(page, observe_navigation=True) if page is not None else False
            except BrowserError as error:
                if error.code != "transport timeout":
                    raise
                self.observation_delayed = True
                self.trace("snapshot_delayed")
        return False

    def observation_ready(self):
        return self.observation is not None and self.observation.done()

    def discard_observation(self):
        self.observation_delayed = False
        if self.observation is not None:
            self.observation.cancel()
            self.observation = None

    def start_navigation(self, action, mode, resume=None, going_back=False, *, transfer=None):
        self.discard_observation()
        self.recovery = None
        self.cancel_navigation()
        origin = self.save()
        task = self._submit(self.fetch_after, action)
        self.navigation = PendingPage(task, mode, origin, resume, going_back, transfer)

    def cancel_navigation(self):
        if self.navigation is not None:
            self.navigation.future.cancel()
            self.navigation = None

    def interrupt_load(self):
        pending = self.navigation
        if pending is None:
            if self.downloading():
                if self.interrupts is not None:
                    task = self._submit(self.browser.cancel_download, self.download.guid)
                    self.navigation = PendingPage(task, "cancel_download", None)
                    return True
                self.browser.cancel_download(self.download.guid)
            return False
        if pending.future.done():
            return False
        stop = None
        if not pending.future.cancel():
            if self.interrupts is not None:
                stop = self.interrupts.submit(self.browser.stop_loading)
            else:
                self.browser.stop_loading()
        pending.future = self._submit(self.restore_interrupted_link, pending.origin, stop)
        pending.mode = "cancel_link"
        return True

    def restore_interrupted_link(self, origin, stop=None):
        disconnected = stop is not None and stop.result() is True
        if origin is None:
            return None, None
        if disconnected and origin.top_address:
            self.browser.navigate(origin.top_address)
            self.browser.focus_frames(origin.frames)
            page = self.browser.snapshot()
            if page.get("top_address") != origin.top_address or page.get("frames", ()) != origin.frames:
                raise BrowserError("O navegador não conseguiu voltar ao elo de origem.")
            return page, None
        page = self.browser.snapshot()
        if location(page) != origin.location or (page.get("tab") or self.browser.handle()) != origin.tab:
            self.return_to(origin, page.get("frames", ()))
            page = self.browser.snapshot()
        if (location(page)[1:], page.get("tab") or self.browser.handle()) != ((origin.entry, origin.frames), origin.tab):
            raise BrowserError("O navegador não conseguiu voltar ao elo de origem.")
        return page, None

    def resume_after_dialog(self):
        if self.navigation is None:
            return False
        # O navegador já recebeu o comando. Consulte a página após a resposta do usuário.
        self.navigation.future = self._submit(self.fetch_after)
        return True

    def fetch_after(self, action=None):
        outcome = action() if action is not None else None
        return self.browser.snapshot(), outcome

    def navigation_ready(self):
        return self.navigation is not None and self.navigation.future.done()

    def saving_field(self):
        return self.navigation is not None and self.navigation.mode in {"edit", "select"}

    def loading_link(self):
        return self.navigation is not None and self.navigation.mode in {"link", "cancel_link"}

    def downloading(self):
        return self.download is not None and not self.download.finished

    def transfer(self):
        return self.navigation.transfer if self.navigation else self.download

    def loading_input(self):
        return self.loading_link() or self.downloading() or (self.navigation is not None and self.navigation.transfer is not None)

    def loading_page(self):
        return self.downloading() or (self.navigation is not None and self.navigation.mode in {"read", "silent", "link"})

    def finish_navigation(self):
        request, self.navigation = self.navigation, None
        try:
            result = request.future.result()
            if request.mode == "cancel_download":
                return request.mode, False, None
            page, outcome = result
        except BrowserError as error:
            if error.code in BROWSER_PROMPTS:
                self.navigation = request
            raise
        origin = request.origin
        if request.mode == "cancel_link":
            if origin:
                self.apply(page, origin.position)
            return request.mode, False, outcome
        self.download_started = page.get("download_started", False)
        arrived = location(page)
        navigated = origin is None or origin.location != arrived
        returned_to_parent = (not request.going_back and origin is not None and
                              is_nested_frame(origin.frames, arrived[2]) and
                              any(entry.location == arrived for entry in self.history))
        resume = None if request.going_back and not navigated else request.resume
        self.apply(page, resume, observe_navigation=returned_to_parent)
        if navigated:
            if request.going_back:
                self.history.pop()
            elif request.resume is None and origin is not None and not returned_to_parent:
                self.history.append(origin)
        return request.mode, navigated, outcome

    def apply(self, page, resume=None, observe_navigation=False):
        self.restored = False
        recovered = page.get("recovered")
        previous = self.cursor.page
        if (not recovered and not self.recovery and observe_navigation and previous
                and previous.get("top_address") and previous["top_address"] == page.get("top_address")
                and previous.get("tab") != page.get("tab")):
            # Um diálogo pode interromper o primeiro mapa após a troca do
            # processo. A nova sessão já perdeu o histórico nativo.
            recovered = "session restarted"
        if recovered:
            self.recovery = (recovered, monotonic() + 2)
        if self.recovery:
            recovered, deadline = self.recovery
            if previous and previous["url"] == page["url"] and previous.get("frames") == page.get("frames"):
                # Uma página dinâmica pode entregar só título e fim no primeiro
                # quadro. Mantenha as setas ativas no mapa anterior enquanto isso.
                key = self.cursor.current["key"]
                if any(item["key"] == key for item in page["items"]):
                    resume = self.cursor.bookmark()
                    self.restored = True
                elif monotonic() < deadline:
                    return False
            self.recovery = None
            self.trace("browser_recovered", reason=recovered, restored=self.restored)
        if "download_started" in page or recovered:
            page = {key: value for key, value in page.items() if key not in ("download_started", "recovered")}
        if resume is None and previous and page.get("version") == previous.get("version") and page == previous:
            return False
        if not recovered and observe_navigation and previous and location(previous) != location(page):
            old_frames, new_frames = location(previous)[2], location(page)[2]
            if is_nested_frame(old_frames, new_frames):
                # O Chrome voltou ao documento pai porque o quadro foi removido.
                while self.history and self.history[-1].frames[:len(new_frames) + 1] == old_frames[:len(new_frames) + 1]:
                    self.history.pop()
                if self.history and self.history[-1].location == location(page):
                    resume = self.history.pop().position
            else:
                self.history.append(self.save())
        self.cursor.replace(page, resume)
        self.trace("snapshot", document=page["document"], count=len(page["items"]),
                   selected=self.cursor.current["text"], index=self.cursor.index)
        return True

    def save(self):
        if self.cursor.page is None:
            return None
        page = self.cursor.page
        document, entry, frames = location(page)
        return HistoryEntry(entry, document, page.get("tab") or self.browser.handle(), self.cursor.bookmark(), frames,
                            page.get("top_address"))

    def refresh_after_action(self, before):
        changed = self.refresh()
        page = self.cursor.page
        navigated = before and location(page) != before.location
        if navigated:
            self.history.append(before)
        return changed

    def open(self, address):
        self.discard_observation()
        before = self.save()
        self.browser.navigate(address)
        self.refresh_after_action(before)

    def back(self, mode=None):
        if not self.history:
            return False
        self.discard_observation()
        previous = self.history[-1]
        frames = location(self.cursor.page)[2]
        if mode and self.worker is not None:
            self.start_navigation(lambda: self.return_to(previous, frames), mode, previous.position, going_back=True)
            return True
        self.return_to(previous, frames)
        self.refresh(resume=previous.position)
        self.history.pop()
        return True

    def return_to(self, previous, frames):
        if self.browser.handle() != previous.tab:
            if previous.top_address:
                # O histórico nativo termina com o processo. V conserva o endereço
                # principal e o caminho de quadros na sessão de leitura.
                self.browser.navigate(previous.top_address)
            else:
                self.browser.close_tab(previous.tab)
        elif not is_nested_frame(frames, previous.frames):
            self.browser.back()
        self.browser.focus_frames(previous.frames)

    def reload(self, mode=None):
        self.discard_observation()
        bookmark = self.cursor.bookmark()
        if mode and self.worker is not None:
            self.start_navigation(self.browser.reload, mode, bookmark)
            return
        self.browser.reload()
        self.refresh(resume=bookmark)
