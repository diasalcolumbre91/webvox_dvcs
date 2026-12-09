"""Posição e deslocamentos na representação sequencial da página."""

from bisect import bisect_left, bisect_right
from urllib.parse import unquote


CONTROLS = frozenset({"link", "button", "edit", "select", "toggle", "frame"})


class ReadingCursor:
    def __init__(self):
        self.page = None
        self.index = 0

    @property
    def current(self):
        return self.page["items"][self.index] if self.page else None

    def replace(self, page, resume=None):
        previous = self.current
        old_page = self.page
        self.page = page
        fragment = unquote(page["url"].partition("#")[2])
        same_document = old_page and old_page["document"] == page["document"]
        if resume is not None:
            previous, old_index = resume
            self.index = self._match(previous, old_index, same_document=False)
        else:
            self.index = self._match(previous, self.index) if same_document else 0
            if fragment and (not same_document or fragment != unquote(old_page["url"].partition("#")[2])):
                self.index = next((i for i, item in enumerate(page["items"])
                                   if fragment == item["htmlId"] or fragment in item.get("anchors", ())), self.index)
        return self.current

    def _match(self, previous, old_index, same_document=True):
        items = self.page["items"]
        if same_document:
            exact = next((i for i, item in enumerate(items) if item["id"] == previous["id"]), None)
            if exact is not None:
                return exact
        matches = [i for i, item in enumerate(items) if item["key"] == previous["key"]]
        if not matches:
            return min(old_index, len(items) - 1)
        return min(matches, key=lambda i: abs(i - old_index))

    def move(self, direction, kinds=None, *, quick=None):
        items = self.page["items"]
        indices = None
        if quick and "quickPositions" in self.page:
            indices = self.page["quickPositions"].get(quick, ())
        elif kinds and "positions" in self.page and (kinds == CONTROLS or len(kinds) == 1):
            indices = self.page["controls"] if kinds == CONTROLS else self.page["positions"].get(next(iter(kinds)), ())
        if indices is not None:
            target = bisect_right(indices, self.index) if direction > 0 else bisect_left(indices, self.index) - 1
            if not 0 <= target < len(indices):
                return None
            self.index = indices[target]
            return self.current
        if quick and kinds is None:
            return None
        end = len(items) if direction > 0 else -1
        for index in range(self.index + direction, end, direction):
            if kinds is None or items[index]["kind"] in kinds:
                self.index = index
                return items[index]
        return None

    def edge(self, last=False):
        self.index = len(self.page["items"]) - 1 if last else 0
        return self.current

    def go_to_access_key(self, letter):
        index = self.page.get("accessKeys", {}).get(letter)
        if index is None:
            return None
        self.index = index
        return self.current

    def jump_paragraphs(self, direction):
        last = len(self.page["items"]) - 1
        lines = self.page.get("readingLines")
        if not lines or not lines[-1]:
            target = self.index + 10 * direction
        elif direction > 0:
            target = bisect_right(lines, lines[self.index] + 20)
        else:
            target = bisect_left(lines, lines[self.index] - 20) - 1
        self.index = max(0, min(last, target))
        return self.current

    def bookmark(self):
        return (self.current, self.index)

    def progress(self):
        return round(100 * self.index / max(1, len(self.page["items"]) - 1))
