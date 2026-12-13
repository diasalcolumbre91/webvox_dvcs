"""Edição dos campos HTML com teclado, tela e eco do DVCS."""


from bisect import bisect_left
import re


REVIEW_WORD = re.compile(r"[^\W\d_]+|-?\d+|[^\s]")
REVIEW_CONSONANTS = frozenset("BCDFGHJKLMNPQRSTVXZ")
REVIEW_WORD_DIRECTIONS = {b"\x00s": -1, b"\x00t": 1}
ERASE_KEYS = {
    b"\x13": ("left", "Apagado à esquerda."),
    b"\x04": ("right", "Apagado à direita."),
    b"\x19": ("line", "Campo apagado."),
}


def units(text):
    # maxlength conta unidades UTF-16, inclusive cada quebra de linha normalizada.
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


class ReviewLine:
    """Posição para leitura de uma linha, seguindo falaPalavra e os saltos do DVTradutor."""

    def __init__(self, text, *, editing=False):
        self.text = text if editing else " ".join(text.replace("\x00", "").splitlines()).expandtabs(1).rstrip()
        self.position = 0
        self.word_starts = [word.start() for word in REVIEW_WORD.finditer(self.text)]

    @staticmethod
    def spell_word(word):
        return (len(word) == 1 and not word.isdecimal()) or set(word.upper()) <= REVIEW_CONSONANTS

    def character(self, direction):
        index = self.position + min(0, direction)
        if 0 <= index < len(self.text):
            self.position += direction
            return self.text[index]
        return None

    def word(self):
        word = REVIEW_WORD.search(self.text, self.position)
        if word is not None:
            self.position = word.end()
            return word.group()
        return None

    def skip_word(self, direction):
        if direction < 0:
            index = bisect_left(self.word_starts, self.position) - 1
            self.position = self.word_starts[index] if index >= 0 else 0
        else:
            word = REVIEW_WORD.match(self.text, self.position)
            following = REVIEW_WORD.search(self.text, word.end() if word else self.position)
            self.position = following.start() if following else len(self.text)


class FieldBuffer:
    """Duas pilhas mantêm a digitação e o deslocamento local em tempo constante."""

    def __init__(self, initial, limit):
        self.lines = initial.split("\n")
        self.limit = limit
        self.size = units(initial)
        self.select_line(0)

    @property
    def position(self):
        return len(self.left)

    @property
    def line_length(self):
        return len(self.left) + len(self.right)

    def select_line(self, index):
        self.index = index
        self.left = list(self.lines[index])
        self.right = []
        self.anchor = None
        self.original = self.lines[index]

    def text(self):
        return "".join(self.left) + "".join(reversed(self.right))

    def save(self):
        self.lines[self.index] = self.text()

    @property
    def selected(self):
        return self.anchor is not None and self.anchor != self.position

    def selection(self):
        if not self.selected:
            return self.text()
        start, end = sorted((self.position, self.anchor))
        return self.text()[start:end]

    def select_all(self):
        self.move(True, edge=True)
        self.anchor = 0

    def seek(self, position, extend=False):
        if not extend:
            self.anchor = None
        elif self.anchor is None:
            self.anchor = self.position
        while self.position > position:
            self.right.append(self.left.pop())
        while self.position < position:
            self.left.append(self.right.pop())

    def restore(self):
        self.size += units(self.original) - units(self.text())
        self.lines[self.index] = self.original
        self.select_line(self.index)
        self.move(False, edge=True)

    def review(self):
        line = ReviewLine(self.text(), editing=True)
        line.position = self.position
        return line

    def delete_word(self):
        if self.selected:
            return self.delete(False)
        line = self.review()
        if self.left and not self.left[-1].isspace():
            line.skip_word(-1)
        start = line.position
        line.skip_word(1)
        if start == line.position:
            return None
        self.seek(start)
        self.seek(line.position, extend=True)
        return self.delete(False)

    def value(self):
        self.save()
        return "\n".join(self.lines)

    def move(self, forward, edge=False, extend=False):
        if not extend:
            self.anchor = None
        elif self.anchor is None:
            self.anchor = self.position
        source, target = (self.right, self.left) if forward else (self.left, self.right)
        if edge:
            target.extend(reversed(source))
            source.clear()
        elif source:
            target.append(source.pop())
            return target[-1]

    def erase(self, side):
        self.anchor = None
        if side in ("left", "line"):
            self.size -= units("".join(self.left))
            self.left.clear()
        if side in ("right", "line"):
            self.size -= units("".join(self.right))
            self.right.clear()

    def delete(self, forward):
        if self.selected:
            start, end = sorted((self.position, self.anchor))
            self.seek(end)
            self.size -= units("".join(self.left[start:]))
            del self.left[start:]
            return ""
        self.anchor = None
        source = self.right if forward else self.left
        if source:
            char = source.pop()
            self.size -= units(char)
            return char

    def insert(self, text):
        if self.selected:
            self.delete(False)
        self.anchor = None
        count = units(text)
        fits = self.limit is None or self.size + count <= self.limit
        if not fits:
            data = text.encode("utf-16-le")[:max(0, self.limit - self.size) * 2]
            text = data.decode("utf-16-le", "ignore")
            count = units(text)
        self.size += count
        if "\n" in text:
            parts = text.split("\n")
            parts[0] = "".join(self.left) + parts[0]
            self.lines[self.index:self.index + 1] = parts
            self.index += len(parts) - 1
            self.left = list(parts[-1])
            self.original = self.text()
        else:
            self.left.extend(text)
        return fits

    def change_line(self, delta, append=False):
        self.save()
        index = self.index + delta
        if append and index == len(self.lines) and (self.limit is None or self.size < self.limit):
            self.lines.append("")
            self.size += 1
        if 0 <= index < len(self.lines):
            self.select_line(index)
            return True
        return False

    def remove_line(self):
        self.save()
        self.size -= units(self.lines.pop(self.index)) + bool(self.lines)
        if not self.lines:
            self.lines.append("")
        self.select_line(min(self.index, len(self.lines) - 1))


class FieldEditor:
    def __init__(self, ui, clipboard, copy):
        self.ui = ui
        self.dvcs = ui.dvcs
        self.clipboard = clipboard
        self.copy = copy
        self.echo = True

    def read_word(self, buffer):
        line = buffer.review()
        word = line.word()
        if word is None:
            self.ui.play_field_beep()
            return
        buffer.seek(line.position)
        self.ui.read_word(word)
        self.ui.trace("field_feedback", action="word", position=buffer.position)

    def skip_word(self, buffer, direction):
        line = buffer.review()
        line.skip_word(direction)
        if line.position == buffer.position:
            self.ui.play_field_beep()
            return
        buffer.seek(line.position, self.ui.shift_pressed())
        self.dvcs.sintClek()
        if not self.secret:
            self.ui.trace("field_feedback", action="word_move", position=buffer.position)

    def copy_selection(self, buffer, cut):
        text = buffer.selection()
        if not text:
            self.ui.play_field_beep()
            return
        try:
            self.copy(text)
        except OSError:
            self.ui.write("Não foi possível copiar o texto.")
            return
        if cut:
            if not buffer.selected:
                buffer.select_all()
            buffer.delete(False)
        self.dvcs.sintClek()
        self.ui.trace("field_feedback", action="cut" if cut else "copy", position=buffer.position)

    def command(self, buffer, key, secret):
        keys = self.dvcs
        if key in (keys.F1, keys.CONTROL_F1, b"\x0b", b"\x03", b"\x18", b"\x00\xff", keys.F12, b"\x1c") and secret:
            self.ui.play_field_beep()
        elif key == keys.F1:
            self.read_word(buffer)
        elif key == keys.CONTROL_F1 or key == b"\xde" and not secret:
            self.ui.announce_field_line(buffer.text())
        elif key == b"\x0b":
            self.ui.speak_native(str(buffer.position + 1))
            self.ui.trace("field_feedback", action="column", position=buffer.position)
        elif key in REVIEW_WORD_DIRECTIONS:
            self.skip_word(buffer, REVIEW_WORD_DIRECTIONS[key])
        elif key in (b"\x03", b"\x18", b"\x00\xff"):
            self.copy_selection(buffer, key == b"\x18")
        elif key == b"\x01":
            buffer.select_all()
        elif key == keys.F4:
            self.echo = not self.echo
            self.ui.write("Fala acionada." if self.echo else "Fala desligada.")
        elif key == keys.CONTROL_F4:
            self.ui.field_speed()
        elif key == keys.F8:
            keys.falaHora()
        elif key == keys.CONTROL_F8:
            keys.falaDia()
        elif key == keys.CONTROL_F11:
            self.ui.battery_status()
        elif key == keys.CONTROL_F9 and self.ui.alt_pressed():
            keys.leitorDeTela()
        elif key == keys.F12:
            self.ui.open_field_target(buffer.text(), buffer.position)
        elif key == b"\x1c":
            self.ui.play_digits(buffer.text())
        else:
            return False
        return True

    def render(self, buffer, secret):
        width = max(2, self.dvcs.screenSize()[0] - 2)
        left = buffer.left[-width:]
        right = buffer.right[-(width - len(left)):] if len(left) < width else []
        view = "".join(left + right[::-1])
        self.dvcs.goToXY(1, 5)
        self.dvcs.clrEol()
        self.dvcs.write("*" * len(view) if secret else view.replace("\0", ""))
        self.dvcs.goToXY(len(left) + 1, 5)

    def run(self, initial, limit, *, secret=False, line_removed=None, insert_lines=False):
        self.secret = secret
        buffer = FieldBuffer(initial, limit)
        keys = self.dvcs
        multiple = line_removed is not None
        clear_secret = False
        self.ui.trace("edit_start", multiline=multiple, limit=limit)
        announce = multiple
        while True:
            if announce:
                self.ui.announce_field_line(buffer.lines[buffer.index])
                announce = False
            self.render(buffer, secret)
            # Não passe pela rotina de registro de teclas, inclusive para senhas.
            key = self.ui.field_key()
            if multiple and key in (keys.CIMA, keys.BAIXO, keys.ENTER, keys.F7):
                if key == keys.F7:
                    buffer.remove_line()
                    line_removed()
                elif key == keys.ENTER and insert_lines:
                    if not buffer.insert("\n"):
                        self.ui.play_field_beep()
                        continue
                    buffer.save()
                elif not buffer.change_line(-1 if key == keys.CIMA else 1, key == keys.ENTER):
                    self.ui.play_field_beep()
                    continue
                announce = True
                continue
            if key == b"\x15":
                buffer.restore()
                clear_secret = False
                for _ in range(3):
                    self.ui.play_field_beep()
                continue
            if key == keys.F1 and self.ui.alt_pressed():
                self.ui.pending_key = keys.F1
                key = b"\x02"
            if self.command(buffer, key, secret):
                continue
            if key in (keys.ESC, keys.TAB, keys.ENTER, keys.CIMA, keys.BAIXO, keys.PAGEUP, keys.PAGEDOWN,
                       keys.CONTROL_F9, b"\x02", b"\n"):
                if key == keys.ENTER:
                    # Avance pelo laço da janela após aplicar a edição e reconciliar a página.
                    self.ui.pending_key = keys.BAIXO
                elif key not in (keys.ESC, b"\x02", b"\n") and not (multiple and key == keys.TAB):
                    self.ui.pending_key = key
                self.ui.trace("edit_end", key=key.hex())
                keys.writeln("")
                if key == keys.ESC and not multiple:
                    return None
                # A senha presente no site nunca entra no buffer. Só Ctrl+Y pede sua remoção.
                if secret and not buffer.size and not clear_secret:
                    return None
                return buffer.value()
            if key in ERASE_KEYS:
                side, message = ERASE_KEYS[key]
                buffer.erase(side)
                if secret and side == "line":
                    clear_secret = True
                self.ui.field_notice("erase_" + side, message)
                continue
            echo = ""
            if key in (keys.ESQUERDA, keys.DIREITA, keys.HOME, keys.END, b"\x00w", b"\x00u"):
                echo = buffer.move(key in (keys.DIREITA, keys.END, b"\x00u"),
                                   key not in (keys.DIREITA, keys.ESQUERDA), self.ui.shift_pressed())
            elif key == b"\x7f":
                echo = buffer.delete_word()
            elif key in (keys.BACKSPACE, keys.DELETE):
                echo = buffer.delete(key == keys.DELETE)
            elif key in (b"\x16", b"\x00\xfe"):
                text = self.clipboard().replace("\r\n", "\n").replace("\r", "\n")
                if text and not buffer.insert(text if multiple else text.replace("\n", " ")):
                    echo = None
            elif len(key) == 1 and key[0] >= 32 and key not in (b"\xde", b"\xdf"):
                echo = key.decode("mbcs", "replace")
                if not buffer.insert(echo):
                    echo = None
                elif not self.echo:
                    echo = ""
            if echo is None:
                if not secret:
                    self.ui.trace("edit_boundary", position=buffer.position, length=buffer.line_length)
                self.ui.play_field_beep()
            elif echo and not secret and not self.ui.waiting():
                if key != keys.DIREITA or not self.ui.alt_pressed() or not self.ui.phonetic(echo):
                    keys.sintSoletra(echo)
