"""Operações de teclado, texto e síntese disponibilizadas pelo DVCS."""

from dataclasses import replace
from pathlib import Path
import ctypes
import sys
import time

from preferencias import FILE_FIELDS, normalize_http_language, proxy_endpoint
from voz import AUDIO_FIELDS, CONFIG_RECORDINGS, SOUND_MODES, AudioSettings, LIANE_API, SpeechSettings, ini_enabled, initialize_speech


PAGE_DISPLAY_LIMIT = 240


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
        self.trace("inspect_open")
        _, key = self.dvcs.sintEdita(text.replace("\x00", "")[:254], 1, 5, 255, False)
        self.dvcs.writeln("")
        self.trace("inspect_close", key=key.hex())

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
