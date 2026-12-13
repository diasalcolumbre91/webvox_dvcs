"""Inicialização da voz configurada pelo Dosvox."""

from contextlib import chdir, nullcontext
from dataclasses import dataclass, replace
import os
from pathlib import Path


LIANE_API = 3
SOUND_MODES = {"N": "normal", "D": "detalhado", "R": "resumido", "T": "texto"}
AUDIO_FIELDS = (
    ("VELOCIDADE", "Velocidade gravada de 0 a 5", 1),
    ("MODOFALA", "Perfil N normal, D detalhado, R resumido, T texto", 1),
    ("BIPAREMLINKS", "Sinal nos elos, S ou N", 1),
    ("FALARCARREGAMENTO", "Anunciar carregamento, S ou N", 1),
    ("FALANDOPONTUACAO", "Ler pontuação no sintetizador gravado, S ou N", 1),
    ("TIPOSAPI", "Tipo da voz alternativa", 2),
    ("VOZSAPI", "Número da voz alternativa", 5),
    ("VELOCSAPI", "Velocidade da voz alternativa", 5),
    ("TOMSAPI", "Tom da voz alternativa", 5),
    ("CLEK", "Sonorizar carregamento, S ou N", 1),
)
CONFIG_RECORDINGS = {
    "VELOCIDADE": "WBVELFAL", "MODOFALA": "WBNIVINF", "FALANDOPONTUACAO": "WBFALAPT",
    "TIPOSAPI": "WBTIPSAP", "VOZSAPI": "WBSAPALT", "VELOCSAPI": "WBVELALT", "TOMSAPI": "WBTOMALT",
    "CLEK": "WBSONREC",
}


def ini_number(read, section, key, default):
    try:
        return int(read(section, key))
    except ValueError:
        return default


def ini_enabled(value, default=False):
    value = value.strip().casefold()
    return value in {"s", "sim", "y", "yes", "true", "1"} if value else default


@dataclass(frozen=True)
class AudioSettings:
    mode: str = "normal"
    link_bell: bool = True
    announce_loading: bool = True
    loading_click: bool = True
    punctuation: bool = False
    compact: bool = False
    fast: bool = False
    notices: str = ""
    tags: str = ""
    normal_tags: str = ""
    detailed_tags: str = ""
    letters: str = ""
    echo_option: bool = True

    @classmethod
    def from_dosvox(cls, read, speed):
        def web(key):
            return read("WEBVOX", key).strip()

        return cls(
            mode=SOUND_MODES.get(web("MODOFALA")[:1].upper(), "normal"),
            link_bell=ini_enabled(web("BIPAREMLINKS"), default=True),
            announce_loading=ini_enabled(web("FALARCARREGAMENTO"), default=True),
            loading_click=web("CLEK")[:1].upper() != "N",
            punctuation=ini_enabled(web("FALANDOPONTUACAO")),
            compact=ini_enabled(read("SINTETIZADOR", f"CORTAFALA{speed}")),
            fast=ini_enabled(read("SINTETIZADOR", f"RAPIDINHO{speed}")),
            letters=read("TRADUTOR", "DIRLETRAS").strip(),
            echo_option=ini_enabled(read("DOSVOX", "ECOAROPCAO"), default=True),
            notices=web("DIRWEBVOX"), tags=web("DIRSOMTAGS"),
            normal_tags=web("AMBWEBTAGS"), detailed_tags=web("AMBWEBTAGS2"),
        )


@dataclass(frozen=True)
class SpeechSettings:
    speed: int
    use_sapi: bool
    api: int
    voice: int
    rate: int
    pitch: int
    liane_folder: Path

    @classmethod
    def from_dosvox(cls, read):
        drive = os.environ.get("SystemDrive", "C:")
        path = read("LIANETTS", "DIR").strip()
        folder = Path(path) if path else Path(f"{drive}/Winvox/lianetts")
        speed = ini_number(read, "WEBVOX", "VELOCIDADE", 0)
        if speed < 1:
            speed = ini_number(read, "TRADUTOR", "VELOCIDADE", 3)
        return cls(
            speed=speed if 1 <= speed <= 5 else 3,
            use_sapi=ini_enabled(read("TRADUTOR", "SAPI")),
            api=ini_number(read, "SERVFALA", "TIPOSAPI", 0),
            voice=ini_number(read, "SERVFALA", "VOZ", 1),
            rate=ini_number(read, "SERVFALA", "VELOCIDADE", 0),
            pitch=ini_number(read, "SERVFALA", "TOM", 0),
            liane_folder=folder,
        )

    def alternative(self, read):
        api = ini_number(read, "WEBVOX", "TIPOSAPI", 0)
        # Sem voz alternativa configurada, Ctrl+F4 conserva a voz atual.
        if api <= 0 and not any(read("WEBVOX", key).strip() for key in ("VOZSAPI", "VELOCSAPI", "TOMSAPI")):
            return None
        api = api if api > 0 else 4
        return replace(self, use_sapi=True, api=api,
                       voice=ini_number(read, "WEBVOX", "VOZSAPI", 1),
                       rate=ini_number(read, "WEBVOX", "VELOCSAPI", 220 if api == 4 else 0),
                       pitch=ini_number(read, "WEBVOX", "TOMSAPI", 110 if api == 4 else 0))

    def directory(self):
        # O MBROLA procura a biblioteca e a base br4 no diretório corrente.
        if self.use_sapi and self.api == LIANE_API and self.liane_folder.is_dir():
            return chdir(self.liane_folder)
        return nullcontext()

    def restart(self, dvcs):
        with self.directory():
            dvcs.sintReinic(self.speed, self.use_sapi, self.api, self.voice, self.rate, self.pitch)
            return dvcs.SAPIPresente()


def initialize_speech(dvcs, wav_directory):
    settings = SpeechSettings.from_dosvox(dvcs.sintAmbiente)
    wav_directory = str(Path(wav_directory).resolve()) if wav_directory else ""
    with settings.directory():
        dvcs.sintInic(settings.speed, wav_directory)
        active = dvcs.SAPIPresente()
    if settings.use_sapi and not active:
        active = settings.restart(dvcs)
    return settings, active
