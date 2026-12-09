"""Confirma o motor Liane e a síntese real pela interface nativa DVCS x86."""

import ctypes
from pathlib import Path
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from interface import DvcsUI
from voz import LIANE_API


def mbrola_path():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetModuleHandleW.argtypes = (ctypes.c_wchar_p,)
    kernel.GetModuleHandleW.restype = ctypes.c_void_p
    kernel.GetModuleFileNameW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint)
    module = kernel.GetModuleHandleW("mbrola.dll")
    path = ctypes.create_unicode_buffer(32768)
    if not module or not kernel.GetModuleFileNameW(module, path, len(path)):
        raise RuntimeError("O motor MBROLA não foi carregado.")
    return Path(path.value)


def main():
    if sys.maxsize > 2**32:
        raise SystemExit("Execute com o Python x86 instalado pelo Webvox.")
    events = {}
    folder = Path.cwd()
    with DvcsUI(ROOT, lambda event, **data: events.update({event: data})) as ui:
        speech = events["speech"]
        if not (speech["configured"] and speech["api"] == LIANE_API and speech["active"]):
            raise RuntimeError(f"A Liane precisa estar configurada e ativa no Dosvox. Estado: {speech}")
        assert Path.cwd() == folder
        print("Liane ativa. MBROLA carregado de", mbrola_path(), flush=True)
        ui.write("Teste da voz Liane. A leitura do Webvox está funcionando.")
        end = time.monotonic() + 3
        while time.monotonic() < end:
            if ui.speaking():
                print("Síntese nativa em execução na janela DVCS.", flush=True)
                return
            time.sleep(0.02)
        raise RuntimeError("O DVCS não sinalizou fala ativa.")


if __name__ == "__main__":
    main()
