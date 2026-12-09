"""Compara a duração da Liane do DVCS com a saída PCM da biblioteca instalada."""

from dataclasses import replace
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import wave


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from interface import DvcsUI
from liane import LianeRenderer, voice_parameters
from voz import LIANE_API, SpeechSettings


TEXT = "Título de teste para conferir a duração da voz Liane no Webvox."


def native_duration(ui, settings):
    if not settings.restart(ui.dvcs):
        raise RuntimeError("O DVCS não ativou a Liane com o ajuste do ensaio.")
    times = []
    for _ in range(2):
        started = monotonic()
        ui.dvcs.sintetiza(TEXT)
        if not ui.speaking():
            raise RuntimeError("O DVCS não indicou fala ativa.")
        while ui.speaking():
            if monotonic() - started > 25:
                raise TimeoutError("A fala do DVCS não terminou.")
            sleep(0.004)
        times.append(monotonic() - started)
    return median(times)


def pcm_duration(settings, database_name, base, target):
    folder = settings.liane_folder.resolve()
    parameters = voice_parameters(settings)
    if parameters is None:
        raise ValueError("A biblioteca aceita velocidade e tom apenas de 1 a 100.")
    with settings.directory(), os.add_dll_directory(str(folder)), os.add_dll_directory(str(folder.parent)):
        renderer = LianeRenderer(folder, database_name or "br4", base or "portug", target)
        data = renderer.render(TEXT.encode("mbcs"), *parameters)
    with wave.open(BytesIO(data), "rb") as audio:
        assert (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) == (16000, 1, 2)
        frames = audio.readframes(audio.getnframes())
        if not frames:
            raise RuntimeError("A síntese em arquivo produziu áudio vazio.")
        return audio.getnframes() / audio.getframerate(), sha256(frames).hexdigest()[:12], *parameters


def isolated_pcm(settings, read, target):
    variables = [settings.speed, settings.use_sapi, settings.api, settings.voice,
                 settings.rate, settings.pitch, str(settings.liane_folder.resolve()),
                 read("LIANETTS", "MBROLA_DB").strip(), read("LIANETTS", "BASE").strip(), str(target)]
    command = [sys.executable, "-X", "utf8", __file__, "--pcm", json.dumps(variables)]
    result = subprocess.run(command, capture_output=True, encoding="utf-8", check=True, timeout=25,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    return json.loads(result.stdout)


def main():
    if sys.maxsize > 2**32:
        raise SystemExit("Execute com o Python x86 instalado pelo Webvox.")
    with DvcsUI(ROOT, lambda *_args, **_fields: None) as ui, TemporaryDirectory() as folder:
        original = ui.speech
        if not original.use_sapi or original.api != LIANE_API:
            raise RuntimeError("Configure a Liane nas seções TRADUTOR e SERVFALA do Dosvox para a comparação.")
        print(f"Liane configurada no Dosvox com velocidade {original.rate} e tom {original.pitch}.", flush=True)
        durations = {}
        combinations = dict.fromkeys(((0, 0), (5, 0), (7, 0), (5, -4), (5, 4), (original.rate, original.pitch)))
        for index, (rate, pitch) in enumerate(combinations):
            settings = replace(original, rate=rate, pitch=pitch)
            native = native_duration(ui, settings)
            pcm, digest, speed, tone = isolated_pcm(settings, ui.dvcs.sintAmbiente, Path(folder) / f"{index}.wav")
            durations[rate, pitch] = pcm, digest
            print(f"Dosvox {rate:>2}/{pitch:>2} · DLL {speed:>3}/{tone:>3} · DVCS {native:.3f} s · "
                  f"PCM {pcm:.3f} s · diferença {100 * (pcm - native) / native:+.2f}% · {digest}", flush=True)
            # A medida do DVCS inclui a abertura da saída e o último ciclo de consulta.
            assert abs(pcm - native) <= max(0.080, native * 0.03), (rate, pitch, native, pcm)
        assert durations[0, 0][0] > durations[5, 0][0] > durations[7, 0][0]
        assert len({durations[5, pitch][1] for pitch in (-4, 0, 4)}) == 3


if __name__ == "__main__":
    if sys.argv[1:2] == ["--pcm"]:
        *settings, folder, database, base, target = json.loads(sys.argv[2])
        print(json.dumps(pcm_duration(SpeechSettings(*settings, Path(folder)), database, base, Path(target))))
    else:
        main()
