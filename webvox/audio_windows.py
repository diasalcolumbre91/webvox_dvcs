"""Fila de reprodução Windows para avisos que o teclado pode interromper."""

from concurrent.futures import ThreadPoolExecutor
from concurrent.interpreters import ExecutionFailed, QueueEmpty, QueueFull, create, create_queue
from contextlib import ExitStack, suppress
import ctypes
from io import BytesIO
from pathlib import Path
from random import Random
from threading import Event, Thread
from time import monotonic
import struct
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


class WaveHeader(ctypes.Structure):
    _fields_ = [
        ("data", ctypes.c_char_p), ("size", ctypes.c_uint), ("recorded", ctypes.c_uint),
        ("user", ctypes.c_size_t), ("flags", ctypes.c_uint), ("loops", ctypes.c_uint),
        ("next", ctypes.c_void_p), ("reserved", ctypes.c_size_t),
    ]


def pcm_format(source):
    channels, width, rate = source.getparams()[:3]
    block = channels * width
    return struct.pack("<HHIIHHH", 1, channels, rate, rate * block, block, 8 * width, 0)


# O perfil Normal usa até nove formatos distintos com aceleração. Reserve
# mais uma saída para arquivos avulsos sem expulsar os sons de navegação.
MAX_PCM_FORMATS = 10


def navigation_formats(recordings):
    formats = {}
    for data in recordings:
        with suppress(EOFError, wave.Error):
            with wave.open(BytesIO(data), "rb") as source:
                formats[pcm_format(source)] = None
                if len(formats) == MAX_PCM_FORMATS - 1:
                    break
    return tuple(formats)


class NavigationWave:
    """Conserva o PCM até o WinMM devolver o buffer com WHDR_DONE."""

    def __init__(self):
        self.device = None
        self.header = None
        self.devices = {}
        self.api = ctypes.windll.winmm

    def prepare(self, fmt):
        if fmt not in self.devices:
            if len(self.devices) == MAX_PCM_FORMATS:
                self.api.waveOutClose(self.devices.popitem()[1])
            handle = ctypes.c_void_p()
            if self.api.waveOutOpen(ctypes.byref(handle), -1, fmt, 0, 0, 0):
                return None
            self.devices[fmt] = handle
        return self.devices[fmt]

    def start(self, data):
        with wave.open(BytesIO(data), "rb") as source:
            fmt = pcm_format(source)
            samples = source.readframes(source.getnframes())
            header = WaveHeader(samples, len(samples))
        self.device = self.prepare(fmt)
        if self.device is None:
            return False
        if self.api.waveOutPrepareHeader(self.device, ctypes.byref(header), ctypes.sizeof(header)):
            return False
        self.header = header
        if self.api.waveOutWrite(self.device, ctypes.byref(header), ctypes.sizeof(header)):
            self.release()
            return False
        return True

    def release(self):
        if self.header is not None:
            if not self.header.flags & 1:
                self.api.waveOutReset(self.device)
            self.api.waveOutUnprepareHeader(self.device, ctypes.byref(self.header), ctypes.sizeof(self.header))
            self.header = None

    def close(self):
        self.release()
        for handle in self.devices.values():
            self.api.waveOutClose(handle)
        self.devices.clear()


class NavigationChannels:
    """Um canal livre para a próxima tecla enquanto o WinMM devolve o PCM interrompido."""

    def __init__(self):
        self.current = NavigationWave()
        self.spare = NavigationWave()
        self.reset = ThreadPoolExecutor(max_workers=1, thread_name_prefix="webvox-wave-reset")
        self.pending = None

    def prepare(self, *formats):
        if self.pending is not None:
            self.pending.result()
            self.pending = None
        for channel in (self.current, self.spare):
            channel.close()
            for fmt in formats:
                channel.prepare(fmt)

    def release(self):
        if self.current.header is None or self.current.header.flags & 1:
            self.current.release()
            return
        # waveOutReset pode aguardar um período do dispositivo. Nunca reutilize
        # o canal nem seu buffer até a devolução pelo Windows.
        previous = self.pending
        self.pending = self.reset.submit(self.current.release)
        self.current, self.spare = self.spare, self.current
        if previous is not None:
            previous.result()

    def close(self):
        self.reset.shutdown()
        self.current.close()
        self.spare.close()


def run_wave_device(commands, changed, results, available, completed=None):
    play = ctypes.windll.winmm.PlaySoundW
    play.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint)
    play.restype = ctypes.c_int

    channels = NavigationChannels()

    def receive():
        while True:
            kernel.WaitForSingleObject(changed, INFINITE)
            try:
                command = commands.get_nowait()
            except QueueEmpty:
                continue
            if not command or len(command) == 4:
                return command
            if len(command) == 1:
                channels.prepare(*command[0])
                continue
            sequence, queued, samples, _, duration = command
            device = channels.current
            started = monotonic()
            try:
                pcm = device.start(samples)
            except (EOFError, wave.Error):
                pcm = False
            # Gravações comprimidas continuam a cargo do decodificador do Windows.
            accepted = pcm or play(samples, None, winsound.SND_MEMORY | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            returned = monotonic()
            report((sequence, queued, started, returned, bool(accepted), False))
            while accepted and (not device.header.flags & 1 if pcm else monotonic() < returned + duration + 0.075):
                if kernel.WaitForSingleObject(changed, 3) == 0 and not commands.empty():
                    if not pcm:
                        play(None, None, 0)
                    kernel.SetEvent(changed)
                    break
            else:
                put_latest(completed, (sequence, bool(accepted)))
            channels.release()

    def report(result):
        if results is not None:
            put_latest(results, result)
            kernel.SetEvent(available)

    try:
        play_commands(receive, play, report)
    finally:
        channels.close()


class WaveQueue:
    def __init__(self, trace):
        self.trace = trace
        self.sequence = 0
        self.commands = create_queue(1)
        self.completed = create_queue(1)
        self.results = create_queue(256) if trace is not None else None
        with ExitStack() as stack:
            self.changed = make_win_event(stack)
            self.available = make_win_event(stack) if trace is not None else None
            self.interpreter = create()
            stack.callback(self.interpreter.close)
            location = Path(getattr(__loader__, "archive", Path(__file__).parent)).resolve()
            self.interpreter.prepare_main(audio_path=str(location), commands=self.commands, changed=self.changed,
                                          results=self.results, available=self.available, completed=self.completed)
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

    def prepare(self, *recordings):
        put_latest(self.commands, (navigation_formats(recordings),))
        kernel.SetEvent(self.changed)

    def submit(self, samples, *, event=None, duration_cue=None, **details):
        self.sequence += 1
        data = bytes(samples) if samples is not None else None
        if self.trace is not None and event is not None:
            kind = "audio_stop_requested" if samples is None else "audio_started"
            self.trace(kind, event=event, backend="WinMM assíncrono", sequence=self.sequence, **details)
        command = (self.sequence, monotonic(), data, samples is None and event is not None)
        put_latest(self.commands, command if duration_cue is None else (*command, duration_cue))
        kernel.SetEvent(self.changed)
        return self.sequence

    def played(self, sequence):
        with suppress(QueueEmpty):
            number, accepted = self.completed.get_nowait()
            if sequence == number:
                if not accepted:
                    raise RuntimeError("O Windows recusou o áudio.")
                return True
        if not self.worker.is_alive():
            raise RuntimeError("A fila de áudio foi encerrada.")
        return False

    def run(self):
        try:
            self.interpreter.exec("run_wave_device(commands, changed, results, available, completed)")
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
