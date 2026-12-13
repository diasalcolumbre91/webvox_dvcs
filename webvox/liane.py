"""Síntese de páginas com a biblioteca Liane instalada no Dosvox."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import ctypes
from hashlib import sha256
from io import BytesIO
from itertools import islice
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
from time import monotonic
import wave

from voz import LIANE_API


# A conversão dos parâmetros foi verificada com esta biblioteca x86.
LIBRARY_SHA256 = "f926a4e82a264f7ea0024def8e0c468c7e5696d1cb20441daada4ac241812545"
FRAGMENT_LENGTH = 320
PREVIEW_LINES = 2
WORD_SPACE = re.compile(r"\s+")


def voice_parameters(settings):
    speed = round(102 - 50 * (0.8 - settings.rate / 15))
    pitch = round(50 * (settings.pitch + 11) / 11)
    if settings.use_sapi and settings.api == LIANE_API and settings.voice == 1:
        if 1 <= speed <= 100 and 1 <= pitch <= 100:
            return speed, pitch
    return None


def speech_fragments(text):
    text = text.strip()
    start = 0
    while len(text) - start > FRAGMENT_LENGTH:
        limit = start + FRAGMENT_LENGTH
        spaces = [match.start() for match in WORD_SPACE.finditer(text, start, limit + 1)]
        boundary = next((offset for offset in reversed(spaces)
                         if offset >= start + FRAGMENT_LENGTH // 2 and text[offset - 1] in ".!?…"),
                        spaces[-1] if spaces else limit)
        yield text[start:boundary]
        spaces_after = WORD_SPACE.match(text, boundary)
        start = spaces_after.end() if spaces_after else boundary
    if start < len(text):
        yield text[start:]


class LianeRenderer:
    """A DLL e o MBROLA só são usados pelo processo de síntese."""

    def __init__(self, folder, database, base, target):
        self.target = target
        self.library = ctypes.WinDLL(str(folder / "lianelib.dll"))
        candidate = folder / database
        voices = [candidate if candidate.is_file() else database,
                  *(folder / f"{base}.{ext}" for ext in ("nrl", "exc", "abr", "pro", "dfn"))]
        self.inputs = [str(value).encode("mbcs") for value in voices]
        self.output = self.bind("setOutputFile", None, ctypes.c_char_p)
        self.open = self.bind("open", ctypes.c_bool, *([ctypes.c_char_p] * 6))
        self.configure = self.bind("config", None, ctypes.c_int, ctypes.c_int)
        self.speak = self.bind("speak", ctypes.c_bool, ctypes.c_char_p)
        self.finish = self.bind("close", None)

    def bind(self, name, result, *arguments):
        function = getattr(self.library, "lianeTTS_" + name)
        function.restype = result
        function.argtypes = arguments
        return function

    def render(self, text, speed, pitch):
        self.output(str(self.target).encode("mbcs"))
        if not self.open(*self.inputs):
            raise OSError("A Liane não abriu a base de síntese.")
        try:
            self.configure(speed, pitch)
            if not self.speak(text):
                raise OSError("A Liane recusou o texto.")
        finally:
            self.finish()
        return self.target.read_bytes()


def serve(folder, database, base, target, requests, responses):
    with ExitStack() as stack:
        stack.enter_context(os.add_dll_directory(str(folder)))
        stack.enter_context(os.add_dll_directory(str(folder.parent)))
        renderer = LianeRenderer(folder, database, base, Path(target))
        for raw in requests:
            try:
                text, speed, pitch = json.loads(raw)
                data = renderer.render(text.encode("mbcs"), speed, pitch)
            except (OSError, ValueError):
                data = b""
            responses.write(struct.pack("<I", len(data)) + data)
            responses.flush()


class LianePageSpeech:
    def __init__(self, folder, database, base, target, waves, *, wake=None, following_lines=None):
        self.configured_folder = folder
        self.waves = waves
        self.wake = wake
        self.following_lines = following_lines
        self.previews = {}
        self.request = None
        self.fragments = iter(())
        self.parameters = None
        self.playing_until = 0
        modules = str(Path(getattr(__loader__, "archive", __file__)).resolve())
        if not modules.endswith(".pyz"):
            modules = str(Path(modules).parent)
        code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                "from liane import serve; serve(Path.cwd(), *sys.argv[2:], sys.stdin.buffer, sys.stdout.buffer)")
        self.process = subprocess.Popen(
            [sys.executable, "-I", "-X", "utf8", "-c", code, modules, database, base, str(target)],
            cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="webvox-liane")

    @classmethod
    def from_dosvox(cls, settings, read, target, waves, *, alternative=None, wake=None, following_lines=None):
        if sys.maxsize > 2**32:
            return None
        settings = next((voice for voice in (settings, alternative) if voice is not None
                         and voice.use_sapi and voice.api == LIANE_API), None)
        if settings is None:
            return None
        folder = settings.liane_folder.resolve()
        try:
            if sha256((folder / "lianelib.dll").read_bytes()).hexdigest() == LIBRARY_SHA256:
                voice = cls(folder, read("LIANETTS", "MBROLA_DB").strip() or "br4",
                            read("LIANETTS", "BASE").strip() or "portug", target, waves,
                            wake=wake, following_lines=following_lines)
                voice.configured_folder = settings.liane_folder
                return voice
        except OSError:
            pass
        return None

    def start(self, text, settings):
        parameters = voice_parameters(settings)
        if parameters is None or self.configured_folder != settings.liane_folder or self.process.poll() is not None:
            return False
        try:
            text.encode("mbcs")
        except UnicodeEncodeError:
            return False
        self.cancel()
        self.fragments = speech_fragments(text)
        self.parameters = parameters
        self.prepare_fragment()
        if self.following_lines is not None:
            self.prepare_following(self.following_lines(text) if self.request else ())
        return self.request is not None

    def prepare_following(self, lines):
        # Use a duração da fala atual para preparar também uma interrupção
        # logo no início da linha seguinte. Só a seleção pode tocar o áudio.
        previous, self.previews = self.previews, {}
        for line in islice(lines, PREVIEW_LINES):
            text = next(speech_fragments(line), None)
            if not text:
                break
            try:
                text.encode("mbcs")
            except UnicodeEncodeError:
                break
            key = text, self.parameters
            if key not in self.previews:
                task = previous.pop(key, None)
                self.previews[key] = task or self.worker.submit(self.render, *key)
        for obsolete in previous.values():
            obsolete.cancel()

    def prepare_fragment(self):
        text = next(self.fragments, None)
        if text is None:
            return
        key = text, self.parameters
        task = self.previews.pop(key, None) or self.worker.submit(self.render, *key)
        self.request = text, task
        if self.wake is not None:
            task.add_done_callback(self.wake)

    def render(self, text, parameters):
        request = json.dumps([text, *parameters]).encode("ascii") + b"\n"
        self.process.stdin.write(request)
        self.process.stdin.flush()
        header = self.process.stdout.read(4)
        if len(header) != 4:
            raise OSError("O processo de voz foi encerrado.")
        (size,) = struct.unpack("<I", header)
        data = self.process.stdout.read(size)
        with wave.open(BytesIO(data), "rb") as audio:
            duration = audio.getnframes() / audio.getframerate()
        return data, duration

    def poll(self, fallback, key_waiting):
        if self.request is None or not self.request[1].done() or monotonic() < self.playing_until:
            return
        text, job = self.request
        self.request = None
        if key_waiting():
            self.fragments = iter(())
            return
        try:
            data, duration = job.result()
        except (OSError, EOFError, wave.Error):
            fallback(" ".join((text, *self.fragments)))
        else:
            self.waves.submit(data, event="liane", duration=duration)
            self.playing_until = monotonic() + duration
            self.prepare_fragment()

    def speaking(self):
        return self.request is not None or monotonic() < self.playing_until

    def cancel(self):
        self.fragments = iter(())
        if self.request is not None:
            self.request[1].cancel()
            self.request = None
        if self.playing_until:
            if monotonic() < self.playing_until:
                self.waves.submit(None, event="liane")
            self.playing_until = 0

    def close(self):
        self.cancel()
        self.process.terminate()
        self.worker.shutdown(cancel_futures=True)
        self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()
