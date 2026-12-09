"""Fila de reprodução Windows para avisos que o teclado pode interromper."""

from concurrent.interpreters import ExecutionFailed, QueueEmpty, QueueFull, create, create_queue
from contextlib import ExitStack, suppress
import ctypes
from io import BytesIO
from pathlib import Path
from random import Random
from threading import Event, Thread
from time import monotonic
import wave
import winsound


def pcm_wave(samples, width, rate):
    output = BytesIO()
    with wave.open(output, "wb") as target:
        target.setparams((1, width, rate, 0, "NONE", "not compressed"))
        target.writeframes(samples)
    return output.getvalue()


def clek_wave(clicks=1):
    # SintClek gera 64 amostras de ruído e 192 de silêncio em PCM mono de 8 bits.
    noise = Random(0)
    samples = bytes(128 + noise.randrange(60) for _ in range(64)) + bytes([128]) * 192
    rate = 11025
    pause = bytes([128]) * (round(rate * 0.050) - len(samples))
    return pcm_wave((samples + pause) * (clicks - 1) + samples, 1, rate)


LINK_BEEP = bytes((128, 112, 96, 80, 64, 80, 96, 112)) * 63 + bytes((128, 112, 96, 80, 64, 80, 96, 128))
LINK_BEEP_RATE = 11025


def prepend_link_beep(recording):
    # Forma de onda de SintBip, reproduzida sem a espera do DVCS nem o descarte das teclas pendentes.
    with wave.open(BytesIO(recording), "rb") as source:
        rate, width, channels = source.getframerate(), source.getsampwidth(), source.getnchannels()
        duration = round(len(LINK_BEEP) * rate / LINK_BEEP_RATE)

        def encode(value):
            if width == 1:
                return bytes((value,)) * channels
            return ((value - 128) << ((width - 1) * 8)).to_bytes(width, "little", signed=True) * channels

        amplitudes = {value: encode(value) for value in set(LINK_BEEP)}
        prefix = b"".join(amplitudes[LINK_BEEP[index * LINK_BEEP_RATE // rate]] for index in range(duration))
        output = BytesIO()
        with wave.open(output, "wb") as target:
            target.setparams(source.getparams())
            target.writeframes(prefix + source.readframes(source.getnframes()))
    return output.getvalue()


def make_win_event(stack):
    handle = kernel.CreateEventW(None, False, False, None)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    stack.callback(kernel.CloseHandle, handle)
    return handle


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.CreateEventW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
kernel.CreateEventW.restype = ctypes.c_void_p
kernel.SetEvent.argtypes = (ctypes.c_void_p,)
kernel.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint)
kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
INFINITE = 0xFFFFFFFF


def put_latest(queue, value):
    while True:
        try:
            queue.put_nowait(value)
            return
        except QueueFull:
            with suppress(QueueEmpty):
                queue.get_nowait()


def play_commands(receive, play, report):
    current = None
    silence = pcm_wave(bytes(4410), 2, 22050)
    flags = winsound.SND_MEMORY | winsound.SND_ASYNC | winsound.SND_NODEFAULT
    try:
        while (command := receive()) is not None:
            sequence, queued_at, samples, report_stop = command
            if samples is None and current is None:
                continue
            started_at = monotonic()
            accepted = play(silence if samples is None else samples, None, flags)
            if samples is None and not accepted:
                accepted = play(None, None, 0)
            if samples is not None or report_stop:
                returned_at = monotonic()
                report((sequence, queued_at, started_at, returned_at, bool(accepted), report_stop))
            # O Windows usa a memória da chamada assíncrona até trocar ou parar o som.
            if accepted or samples is None:
                current = samples
    finally:
        play(None, None, 0)


def run_wave_device(commands, changed, results, available):
    play = ctypes.windll.winmm.PlaySoundW
    play.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint)
    play.restype = ctypes.c_int

    def receive():
        while True:
            kernel.WaitForSingleObject(changed, INFINITE)
            with suppress(QueueEmpty):
                return commands.get_nowait()

    def report(result):
        if results is not None:
            put_latest(results, result)
            kernel.SetEvent(available)

    play_commands(receive, play, report)


class WaveQueue:
    def __init__(self, trace):
        self.trace = trace
        self.sequence = 0
        self.commands = create_queue(1)
        self.results = create_queue(256) if trace is not None else None
        with ExitStack() as stack:
            self.changed = make_win_event(stack)
            self.available = make_win_event(stack) if trace is not None else None
            self.interpreter = create()
            stack.callback(self.interpreter.close)
            location = Path(getattr(__loader__, "archive", Path(__file__).parent)).resolve()
            self.interpreter.prepare_main(audio_path=str(location), commands=self.commands, changed=self.changed,
                                          results=self.results, available=self.available)
            self.interpreter.exec("import sys; sys.path.insert(0, audio_path); from audio_windows import run_wave_device")
            if trace is not None:
                self.finished = Event()
                self.reader = Thread(target=self.read_results, daemon=True, name="webvox-medicao-wav")
                self.reader.start()
                stack.callback(self.stop_reader)
            self.worker = Thread(target=self.run, daemon=True, name="webvox-wav")
            self.worker.start()
            stack.callback(self.stop_worker)
            self.resources = stack.pop_all()

    def submit(self, samples, *, event=None, **details):
        self.sequence += 1
        data = bytes(samples) if samples is not None else None
        if self.trace is not None and event is not None:
            kind = "audio_stop_requested" if samples is None else "audio_started"
            self.trace(kind, event=event, backend="WinMM assíncrono", sequence=self.sequence, **details)
        put_latest(self.commands, (self.sequence, monotonic(), data, samples is None and event is not None))
        kernel.SetEvent(self.changed)
        return self.sequence

    def run(self):
        try:
            self.interpreter.exec("run_wave_device(commands, changed, results, available)")
        except ExecutionFailed as error:
            if self.trace is not None:
                self.trace("audio_error", error=str(error))

    def read_results(self):
        while True:
            kernel.WaitForSingleObject(self.available, INFINITE)
            with suppress(QueueEmpty):
                while True:
                    sequence, queued, started, returned, accepted, stopped = self.results.get_nowait()
                    self.trace("audio_device_stop" if stopped else "audio_device",
                               sequence=sequence, accepted=accepted, time=returned,
                               queue_ms=(started - queued) * 1000, winmm_ms=(returned - started) * 1000)
            if self.finished.is_set():
                break

    def stop_worker(self):
        put_latest(self.commands, None)
        kernel.SetEvent(self.changed)
        self.worker.join()

    def stop_reader(self):
        self.finished.set()
        kernel.SetEvent(self.available)
        self.reader.join()

    def close(self):
        self.resources.close()


SIGNED_TO_UNSIGNED = bytes(range(128, 256)) + bytes(range(128))


def compact_block(samples, rate):
    if len(samples) < 1000:
        return samples
    scale = 1 if rate == 11025 else 4
    distance, window = 80 * scale, 50 * scale

    def peak(start):
        section = samples[start:start + window + 1]
        return start + section.index(max(section))

    position = peak(200 * scale)
    output = bytearray(samples[:position])
    while position < len(samples) - 2 * (distance + window):
        first = peak(position + distance)
        position = peak(first + distance)
        output.extend(samples[first:position])
    while position < len(samples) and abs(samples[len(output)] - 128) > 20:
        output.append(samples[position])
        position += 1
    return output


def compact_pcm(path, fast):
    """Aplica a compactação em blocos do DVTradutor aos WAV mono antes de enfileirar."""
    with wave.open(str(path), "rb") as source:
        width = source.getsampwidth()
        if source.getnchannels() != 1 or width not in (1, 2):
            return None
        rate = source.getframerate()
        if fast:
            rate = rate * 3 // 2
        remaining = source.getnframes()
        block = 8192 // width
        frames = bytearray()
        while remaining:
            count = min(block, remaining)
            if block < remaining < block + 256 // width:
                count = block - 256 // width
            samples = source.readframes(count)
            if not samples:
                break
            if width == 2:
                samples = samples[1::2].translate(SIGNED_TO_UNSIGNED)
            frames.extend(compact_block(samples, rate))
            remaining -= count
    output = BytesIO()
    with wave.open(output, "wb") as target:
        target.setparams((1, 1, rate, 0, "NONE", "not compressed"))
        target.writeframes(frames)
    return output.getvalue(), len(frames) / rate
