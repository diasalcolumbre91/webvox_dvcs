"""Operações de teclado, texto e síntese disponibilizadas pelo DVCS."""

from bisect import bisect_left
from contextlib import contextmanager
from ctypes import wintypes
from dataclasses import replace
from itertools import islice
from pathlib import Path
import ctypes
import re
import sys
import time
from textwrap import TextWrapper

from exportacao import copy_to_clipboard
from preferencias import FILE_FIELDS, normalize_http_language, proxy_endpoint
from voz import AUDIO_FIELDS, CONFIG_RECORDINGS, SOUND_MODES, AudioSettings, LIANE_API, SpeechSettings, ini_enabled, initialize_speech


PAGE_DISPLAY_LIMIT = 240
REVIEW_WORD = re.compile(r"[^\W\d_]+|-?\d+|[^\s]")
REVIEW_CONSONANTS = frozenset("BCDFGHJKLMNPQRSTVXZ")
REVIEW_WORD_DIRECTIONS = {b"\x00s": -1, b"\x00t": 1}
REVIEW_VERTICAL_KEYS = {b"\x00q": b"\x00H", b"\x00r": b"\x00P"}
SHIFTED_HEADING_CHARS = b"!@#$%^"


def translate_heading_key(message, key_state):
    if (message.message == 0x0100 and 0x31 <= message.wParam <= 0x36 and key_state(0x10) < 0
            and key_state(0x11) >= 0 and key_state(0x12) >= 0):
        # Antes de TranslateMessage, para Shift+6 funcionar também com a tecla morta do ABNT.
        message.message = 0x0102
        message.wParam = SHIFTED_HEADING_CHARS[message.wParam - 0x31]


@contextmanager
def navigation_keyboard(enabled):
    user = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    user.SetWindowsHookExW.argtypes = (ctypes.c_int, callback_type, wintypes.HINSTANCE, wintypes.DWORD)
    user.SetWindowsHookExW.restype = wintypes.HANDLE
    user.CallNextHookEx.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    user.CallNextHookEx.restype = ctypes.c_ssize_t
    user.UnhookWindowsHookEx.argtypes = (wintypes.HANDLE,)
    user.GetKeyState.argtypes = (ctypes.c_int,)
    user.GetKeyState.restype = ctypes.c_short

    @callback_type
    def translate(code, removed, address):
        if code >= 0 and removed == 1 and address and enabled():
            translate_heading_key(wintypes.MSG.from_address(address), user.GetKeyState)
        return user.CallNextHookEx(None, code, removed, address)

    hook = user.SetWindowsHookExW(3, translate, None, ctypes.windll.kernel32.GetCurrentThreadId())
    try:
        yield
    finally:
        if hook:
            user.UnhookWindowsHookEx(hook)


class ReviewLine:
    """Posição para leitura de uma linha, seguindo falaPalavra e os saltos do DVTradutor."""

    def __init__(self, text):
        self.text = " ".join(text.replace("\x00", "").splitlines()).expandtabs(1).rstrip()
        self.position = 0
        self.word_starts = [word.start() for word in REVIEW_WORD.finditer(self.text)]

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


class DvcsUI:
    def __init__(self, root, trace, *, sound_profile=None):
        module_dir = Path(root) / "vendor" / "dvcs"
        sys.path.insert(0, str(module_dir))
        import dvcs
        self.dvcs = dvcs
        self.trace = trace
        self.sound_profile = sound_profile
        self.recording_interrupted = False
        self.pending_key = None
        self.voice_requested = False
        self.navigation_text = None
        self.page_voice = None
        self.play_review_beep = self.dvcs.sintBip
        self.navigation_keys = False

    def __enter__(self):
        # A pasta vazia permite a sintSom receber os caminhos absolutos do catálogo.
        self.speech, active = initialize_speech(self.dvcs, "")
        self.alternative = self.speech.alternative(self.dvcs.sintAmbiente)
        self.alternate_active = False
        self.audio = AudioSettings.from_dosvox(self.dvcs.sintAmbiente, self.speech.speed)
        if self.sound_profile:
            self.audio = replace(self.audio, mode=self.sound_profile)
        self.dvcs.sintFalaPont(self.audio.punctuation)
        self.dvcs.clrScr()
        self.dvcs.setWindowTitle("Webvox")
        self.report_speech(self.speech, active)
        self.trace("audio_profile", level=self.speech.speed, mode=self.audio.mode,
                   compact=self.audio.compact, fast=self.audio.fast)
        return self

    def report_speech(self, settings, active):
        self.trace("speech", configured=settings.use_sapi, active=active,
                   api=settings.api, voice=settings.voice, speed=settings.rate, pitch=settings.pitch)
        if settings.use_sapi and not active:
            message = "A síntese configurada no dosvox.ini não foi ativada."
            if settings.api == LIANE_API:
                message = "A voz Liane não iniciou. Confira a pasta LIANETTS no dosvox.ini."
            self.write(message, speak=False)

    def change_voice(self):
        if self.alternative is None:
            self.write("Configure uma voz alternativa na seção WEBVOX do dosvox.ini.")
            return
        settings = self.speech if self.alternate_active else self.alternative
        active = settings.restart(self.dvcs)
        if settings is self.alternative and not active:
            self.report_speech(settings, active)
            self.report_speech(self.speech, self.speech.restart(self.dvcs))
            self.write("A voz alternativa não iniciou. Voz original restaurada.")
            return
        self.alternate_active = settings is self.alternative
        self.report_speech(settings, active)
        return "alternative" if self.alternate_active else "original"

    def play_recording(self, name):
        # sintSom aguarda o WAV ou o interrompe quando o teclado do DVCS recebe entrada.
        self.dvcs.sintSom(name)
        self.recording_interrupted = self.waiting()
        return self.recording_interrupted

    def configure_webvox(self, recordings=None, *, current_profile=None):
        read = self.dvcs.sintAmbiente
        self.dvcs.formCria()
        defaults = ("0", "N", "S", "S", "N", "", "", "", "", "S")
        audio_fields = [(*field, default) for field, default in zip(AUDIO_FIELDS, defaults)]
        audio_keys = {key for key, _, _, _ in audio_fields}
        uppercase = audio_keys | {"COMPROXY"}
        fields = [*audio_fields, *FILE_FIELDS]
        original = {}
        profile_key = next((key for key, mode in SOUND_MODES.items() if mode == current_profile), None)
        for key, label, size, default in fields:
            value = read("WEBVOX", key).strip() or default
            if key == "MODOFALA" and profile_key:
                value = profile_key
            original[key] = (value.upper() if key in uppercase else value)[:size]
            sound = (recordings or {}).get(CONFIG_RECORDINGS.get(key))
            self.dvcs.formCampo(str(sound.resolve().with_suffix("")) if sound else "", label, original[key], size)
        entries, _ = self.dvcs.formEdita(True)
        changed = {}
        for key, label, _, _ in fields:
            value = entries.get(label, original[key]).strip()
            if key in uppercase:
                value = value.upper()
            if value != original[key]:
                changed[key] = value
        if not changed:
            return None
        if changed.get("VELOCIDADE", "0") not in set("012345") or changed.get("MODOFALA", "N") not in set("NDRT"):
            self.write("Confira a velocidade de 0 a 5 e a letra do perfil sonoro.")
            return None
        if changed.get("COMPROXY", "N") not in {"S", "N"}:
            self.write("Use S ou N no campo de proxy HTTP.")
            return None
        if changed.get("CLEK", "S") not in {"S", "N"}:
            self.write("Use S ou N no campo de som de carregamento.")
            return None
        if "ACCEPTLANGUAGE" in changed:
            try:
                normalize_http_language(changed["ACCEPTLANGUAGE"])
            except ValueError as error:
                self.write(str(error))
                return None
        proxy_keys = {"COMPROXY", "ENDERPROXY", "PORTAPROXY"}
        updated = original | changed
        if proxy_keys.intersection(changed) and ini_enabled(updated["COMPROXY"]):
            try:
                proxy_endpoint(updated["ENDERPROXY"], updated["PORTAPROXY"])
            except ValueError as error:
                self.write(str(error))
                return None
        if not self.confirm("Salvar a configuração do Webvox no dosvox.ini?"):
            return None
        for key, value in changed.items():
            self.dvcs.sintGravaAmbiente("WEBVOX", key, value)
        if set(changed) - audio_keys - {"EDITOR"}:
            self.write("As mudanças de rede e diretórios entram em vigor ao reabrir o Webvox.")
        if not audio_keys.intersection(changed):
            return None
        settings = SpeechSettings.from_dosvox(read)
        if settings != self.speech or self.alternate_active:
            self.report_speech(settings, settings.restart(self.dvcs))
        self.speech = settings
        self.alternative = settings.alternative(read)
        self.alternate_active = False
        self.audio = AudioSettings.from_dosvox(read, settings.speed)
        if current_profile is not None and "MODOFALA" not in changed:
            self.audio = replace(self.audio, mode=current_profile)
        self.dvcs.sintFalaPont(self.audio.punctuation)
        return self.audio

    def __exit__(self, *_):
        self.dvcs.sintFim()

    def key(self, blocking=True):
        if not blocking and not self.waiting():
            return None
        key = self.pending_key or self.dvcs.dvcsLeTecla(False)
        self.pending_key = None
        self.trace("key", key=key.hex())
        return key

    def waiting(self):
        return self.pending_key is not None or self.dvcs.keyPressed()

    @staticmethod
    def wait_input(milliseconds):
        # QS_ALLINPUT e MWMO_INPUTAVAILABLE acordam o laço quando chega uma mensagem da janela.
        ctypes.windll.user32.MsgWaitForMultipleObjectsEx(0, None, milliseconds, 0x04FF, 0x0004)

    def write(self, text, speak=True):
        text = str(text).replace("\x00", "")
        self.trace("message", text=text, speak=speak)
        if speak:
            if self.page_voice is not None:
                self.page_voice.cancel()
            self.recording_interrupted = False
            self.voice_requested = True
        action = self.dvcs.sintWriteln if speak else self.dvcs.writeln
        action(text)

    def write_page(self, text):
        text = str(text).replace("\x00", "")
        if not self.start_page_voice(text):
            self.write(text)
            return
        self.trace("message", text=text, speak=True)
        self.show_page_text(text)

    def show_page_text(self, text):
        # Uma escrita longa bloqueia o teclado nativo. A fala e a posição ainda usam o item inteiro.
        if self.page_voice is not None and len(text) > PAGE_DISPLAY_LIMIT:
            text = text[:PAGE_DISPLAY_LIMIT] + "..."
        self.dvcs.writeln(text)

    def start_page_voice(self, text):
        if self.page_voice is None:
            return False
        settings = self.alternative if self.alternate_active else self.speech
        if not self.page_voice.start(text, settings):
            return False
        if self.voice_requested:
            self.dvcs.sintPara()
        self.voice_requested = False
        self.recording_interrupted = False
        return True

    def stop_speech(self):
        self.navigation_text = None
        if self.page_voice is not None:
            self.page_voice.cancel()
        if not self.recording_interrupted:
            self.dvcs.sintPara()
        self.recording_interrupted = False
        self.voice_requested = False
        self.trace("speech_stop")

    def stop_for_navigation(self):
        self.navigation_text = None
        if self.page_voice is not None:
            self.page_voice.cancel()
        if self.voice_requested:
            self.stop_speech()

    def defer_navigation_text(self, text, delay=0.035):
        text = str(text).replace("\x00", "")
        self.show_page_text(text)
        self.navigation_text = text, time.monotonic() + delay

    def speak_navigation_text(self, now):
        if self.page_voice is not None:
            self.page_voice.poll(self.speak_native, self.waiting)
        if self.navigation_text and now >= self.navigation_text[1] and not self.waiting():
            text, _ = self.navigation_text
            self.navigation_text = None
            self.trace("message", text=text, speak=True)
            if not self.start_page_voice(text):
                self.speak_native(text)
            return True
        return False

    def speak_native(self, text):
        self.voice_requested = True
        self.dvcs.sintetiza(text)

    def speaking(self):
        return ((self.page_voice is not None and self.page_voice.speaking())
                or self.dvcs.sintFalando() is True)

    def shift_pressed(self):
        return bool(ctypes.windll.user32.GetKeyState(0x10) & 0x8000)

    def caps_lock(self):
        return bool(ctypes.windll.user32.GetKeyState(0x14) & 1)

    def edit(self, prompt, initial="", down=None, navigate=False):
        self.dvcs.clrScr()
        self.write(prompt)
        value, exit_key = self.dvcs.sintEdita(initial.replace("\x00", ""), 1, 5, 255, True)
        self.trace("edit_end", key=exit_key.hex())
        self.dvcs.writeln("")
        if down and exit_key in (self.dvcs.BAIXO, self.dvcs.BAIXO[-1:]):
            return down()
        if navigate and exit_key in (b"H", b"P", b"I", b"Q"):
            self.pending_key = b"\0" + exit_key
        return None if exit_key == self.dvcs.ESC else value

    def edit_textarea(self, initial, line_removed):
        lines = initial.split("\n")
        index = 0
        self.write("Cima e Baixo percorrem as linhas. Enter avança ou acrescenta uma linha. F7 remove a linha. Escape conclui.")
        while True:
            self.dvcs.clrScr()
            current = lines[index]
            label = f"Linha {index + 1}."
            try:
                encoded = current.encode("mbcs")
                fits = "\x00" not in current and len(encoded) <= 255 and encoded.decode("mbcs") == current
            except UnicodeEncodeError:
                fits = False
            if fits:
                self.write(f"{label} {current}" if current else label)
                edited, key = self.dvcs.sintEdita(current, 1, 5, 255, True)
                self.trace("edit_end", key=key.hex())
                if edited != current.rstrip(" "):
                    lines[index] = edited
                if len(key) == 1 and key not in (self.dvcs.ESC, self.dvcs.TAB, self.dvcs.ENTER):
                    key = b"\0" + key
            else:
                self.write(f"{label} Fora do limite do editor DVCS. Use a janela do navegador para editar esta linha.")
                key = self.key()

            if key in (self.dvcs.ESC, self.dvcs.TAB):
                return "\n".join(lines)
            if key == self.dvcs.CIMA:
                index = max(0, index - 1)
            elif key == self.dvcs.F7:
                lines.pop(index)
                if not lines:
                    lines.append("")
                index = min(index, len(lines) - 1)
                line_removed()
            elif key in (self.dvcs.ENTER, self.dvcs.BAIXO):
                if key == self.dvcs.ENTER and index == len(lines) - 1:
                    lines.append("")
                index = min(index + 1, len(lines) - 1)

    def password(self):
        self.write("Digite a senha. A digitação fica oculta. Enter conclui.")
        return self.dvcs.sintSenha()

    def spell(self, text):
        self.dvcs.sintSoletra(text)

    def inspect_text(self, text):
        line = ReviewLine(text)
        columns, rows = self.dvcs.screenSize()
        width = min(columns - 1, 254)
        row = min(5, rows)
        start = 0
        self.trace("inspect_open")
        while True:
            position = line.position
            start = min(position, max(start, position - width + 1))
            self.dvcs.goToXY(1, row)
            self.dvcs.clrEol()
            self.dvcs.write(line.text[start:start + width])
            self.dvcs.goToXY(position - start + 1, row)
            key = self.key()
            self.stop_speech()
            exit_key = REVIEW_VERTICAL_KEYS.get(key, key)
            if exit_key in (self.dvcs.ESC, self.dvcs.ENTER, self.dvcs.TAB, self.dvcs.CIMA, self.dvcs.BAIXO):
                self.dvcs.goToXY(1, min(row + 1, rows))
                self.trace("inspect_close", key=key.hex())
                return exit_key
            self.review_line_key(line, key)

    def review_line_key(self, line, key):
        dvcs = self.dvcs
        if key in (dvcs.ESQUERDA, dvcs.DIREITA, dvcs.BACKSPACE):
            direction = 1 if key == dvcs.DIREITA else -1
            character = line.character(direction)
            if character is None:
                self.review_boundary(line)
            elif key != dvcs.BACKSPACE:
                self.spell(character)
                self.trace("inspect_feedback", action="character", position=line.position)
        elif key in (dvcs.HOME, dvcs.END, b"\x00w", b"\x00u"):
            line.position = 0 if key in (dvcs.HOME, b"\x00w") else len(line.text)
            self.review_boundary(line)
        elif key == dvcs.F1:
            word = line.word()
            if word is None:
                self.review_boundary(line)
            else:
                if (len(word) == 1 and not word.isdecimal()) or set(word.upper()) <= REVIEW_CONSONANTS:
                    self.spell(word)
                else:
                    self.speak_native(word)
                self.trace("inspect_feedback", action="word", position=line.position)
        elif key in REVIEW_WORD_DIRECTIONS:
            line.skip_word(REVIEW_WORD_DIRECTIONS[key])
            if line.position in (0, len(line.text)):
                self.review_boundary(line)
            else:
                dvcs.sintClek()
                self.trace("inspect_feedback", action="word_move", position=line.position)
        elif key == dvcs.CONTROL_F1:
            self.speak_native(line.text)
            self.trace("inspect_feedback", action="line", position=line.position)
        elif key == b"\x0b":
            self.speak_native(str(line.position + 1))
        elif key in (b"\x03", b"\x00\xff"):
            try:
                copy_to_clipboard(line.text)
                dvcs.sintClek()
            except OSError:
                self.write("Não foi possível copiar o texto.")

    def review_boundary(self, line):
        self.play_review_beep()
        self.trace("inspect_feedback", action="boundary", position=line.position)

    def review_screen(self, items):
        columns, rows = self.dvcs.screenSize()
        wrapper = TextWrapper(width=min(columns - 1, 254))
        lines = (line for item in items for line in wrapper.wrap(item.replace("\x00", "")))
        self.dvcs.clrScr()
        count = 0
        for count, line in enumerate(islice(lines, rows), start=1):
            self.dvcs.goToXY(1, count)
            self.dvcs.write(line)
        self.dvcs.goToXY(1, 1)
        self.trace("screen_review_open", lines=count)
        self.dvcs.leitorDeTela()
        self.dvcs.clrScr()
        self.trace("screen_review_close")

    def popup(self, label, options):
        self.trace("menu_open", label=label)
        self.dvcs.popupMenuCria(1, 2, 70, min(len(options), 15), self.dvcs.MAGENTA)
        for text, sound in options:
            self.dvcs.popupMenuAdiciona(str(sound.resolve().with_suffix("")) if sound else "", text)
        selected = self.dvcs.popupMenuSeleciona() - 1
        self.trace("menu_close", label=label, index=selected)
        return selected if selected >= 0 else None

    def confirm(self, prompt):
        self.write(prompt)
        while True:
            key = self.key()
            if key in (self.dvcs.CIMA, self.dvcs.BAIXO):
                return self.popup("Confirmação", [("Sim", None), ("Não", None)]) == 0
            key = key.lower()
            if key in (b"s", b"n", b"\r", b"\x1b"):
                return key in (b"s", b"\r")

    def choose(self, label, options, start=0, limit=None, number=None, shortcuts=None, *, feedback=None):
        """Menu paginado por uma opção com a mesma navegação por setas."""
        if not options:
            self.write("Nenhuma opção disponível.")
            return None
        self.write(f"{label}. Use as setas. Enter confirma e Escape cancela.")
        index = min(start, len(options) - 1)
        while True:
            self.write(f"{index + 1} de {len(options)}. {options[index]}")
            while True:
                key = self.key()
                self.stop_speech()
                shortcut = key.lower() if len(key) == 1 else key
                if shortcuts and shortcut in shortcuts:
                    return shortcuts[shortcut], index
                if key == self.dvcs.CIMA:
                    if feedback and index == 0:
                        feedback("first")
                    index = max(0, index - 1)
                    break
                if key in (self.dvcs.BAIXO, self.dvcs.TAB):
                    if feedback and index == len(options) - 1:
                        feedback("last")
                    index = min(len(options) - 1, index + 1)
                    break
                if key == self.dvcs.ESQUERDA:
                    break
                if key == self.dvcs.DIREITA:
                    self.spell(options[index])
                    continue
                if key == self.dvcs.HOME:
                    index = 0
                    break
                if key == self.dvcs.END:
                    index = len(options) - 1
                    break
                if key == self.dvcs.PAGEUP:
                    index = max(0, index - 10)
                    break
                if key == self.dvcs.PAGEDOWN:
                    index = min(len(options) - 1, index + 10)
                    break
                if number and key.lower() == b"g":
                    index = number(index)
                    break
                if key == self.dvcs.ENTER:
                    if limit is None or limit(index):
                        return index
                    self.write("Opção indisponível.")
                if key == self.dvcs.ESC:
                    return None
                if feedback and len(key) == 1 and 32 <= key[0] < 127:
                    feedback("invalid")

    def deadline(self):
        # Intervalo mínimo entre itens mesmo sem sintetizador instalado.
        return time.monotonic() + 0.25
