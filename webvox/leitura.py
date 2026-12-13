"""Posição e deslocamentos na representação sequencial da página."""

from bisect import bisect_left, bisect_right
from copy import copy
from urllib.parse import unquote


CONTROLS = frozenset({"link", "button", "edit", "select", "toggle", "frame"})


def line_starts(item, margin):
    """O DOM já compactou os espaços. Só uma palavra maior que a margem exige um corte interno."""
    starts = [0]
    if margin and item.get("paragraph"):
        text = item["text"]
        start = 0
        while start + margin < len(text):
            end = start + margin
            space = text.rfind(" ", start, end + 1)
            start = space + 1 if space >= start else end
            starts.append(start)
    return starts


class ReadingCursor:
    def __init__(self):
        self.page = None
        self.margin = 0
        self.index = 0

    @property
    def index(self):
        return self._index

    @index.setter
    def index(self, index):
        # Os atalhos, as referências e a exportação usam os índices do DOM sem quebras.
        self._index = index
        self._reflow()

    def _reflow(self):
        self._line = 0
        self._starts = line_starts(self.page["items"][self.index], self.margin) if self.page else [0]

    def set_margin(self, margin):
        if margin < 0:
            raise ValueError("A margem não pode ser negativa.")
        offset = self._starts[self._line]
        self.margin = margin
        self._reflow()
        self._seek(offset)

    def _seek(self, offset):
        self._line = bisect_right(self._starts, offset) - 1

    def focus_term(self, term):
        if len(self._starts) == 1:
            return
        text = self.page["items"][self.index]["text"]
        offset = text.casefold().find(term)
        if offset < 0:
            return
        # A busca transforma algumas letras em dois caracteres, por exemplo ß em ss.
        self._line = 0
        for start, end in zip(self._starts, self._starts[1:]):
            offset -= len(text[start:end].casefold())
            if offset < 0:
                break
            self._line += 1

    def review_lines(self):
        reader = copy(self)
        yield reader.current["text"]
        while item := reader.move(1):
            yield item["text"]

    def peek(self, direction, kinds=None):
        return copy(self).move(direction, kinds)

    def following_lines(self, spoken):
        """Percorre o texto seguinte sem mover a seleção nem atravessar um formulário."""
        if not self.page or self.current["text"] != spoken:
            return
        reader = copy(self)
        while following := reader.move(1):
            if following["kind"] not in {"text", "heading", "link", "image"}:
                return
            yield following["text"]

    @property
    def current(self):
        if not self.page:
            return None
        item = self.page["items"][self.index]
        if len(self._starts) == 1:
            return item
        start = self._starts[self._line]
        end = self._starts[self._line + 1] if self._line + 1 < len(self._starts) else None
        return dict(item, text=item["text"][start:end].rstrip(), lineOffset=start,
                    tags=item["tags"] if not start else [])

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
        if previous and (same_document or resume is not None) and previous.get("lineOffset"):
            selected = page["items"][self.index]
            if selected["id"] == previous["id"] or selected["key"] == previous["key"]:
                self._seek(previous["lineOffset"])
        return self.current

    def _match(self, previous, old_index, same_document=True):
        items = self.page["items"]
        field = "id" if same_document else "key"
        if old_index < len(items) and items[old_index][field] == previous[field]:
            return old_index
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
        if not quick and kinds is None and 0 <= self._line + direction < len(self._starts):
            self._line += direction
            return self.current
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
                if direction < 0 and kinds is None:
                    self._line = len(self._starts) - 1
                return self.current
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
