"""Confere o término dos WAV antes da voz nativa SAPI 5 em um DVCS isolado."""

from dataclasses import replace
from pathlib import Path
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
LOG = ROOT / "pesquisa" / "sequencia-sapi.log"


def exercise():
    from apresentacao import Presentation
    from audio_windows import WaveQueue
    from interface import DvcsUI
    from sons import SoundLibrary, SoundPlayer
    from voz import AudioSettings

    entries = []

    def trace(name, **data):
        if name in ("cue_finished", "audio_started", "message", "audio_device", "audio_error"):
            entries.append((time.monotonic(), name, data))
            print(*entries[-1], flush=True)

    with DvcsUI(ROOT, trace) as ui:
        voice = replace(ui.speech, api=5, use_sapi=True, voice=2, rate=1, pitch=0)
        assert voice.restart(ui.dvcs)
        print("SAPI 5 ativa", flush=True)
        queue = WaveQueue(trace)
        try:
            player = SoundPlayer(SoundLibrary(ROOT), trace, lambda: False, queue=queue, wait_input=ui.wait_input)
            for mode in ("normal", "detalhado"):
                player.configure(AudioSettings(mode=mode))
                reader = Presentation(ui, player, trace)
                for kind, label, tags, event, expected in (
                    ("form", "Cadastro", ["FORM"], f"tag:{mode}:FORM", "Cadastro"),
                    ("link", "Conheça o projeto", ["A HREF"], f"tag:{mode}:A HREF", "Conheça o projeto"),
                    ("button", "Enviar", ["INPUT"], "button", "Botão Enviar." if mode == "detalhado" else "Enviar"),
                    ("toggle", "Notícias", ["INPUT"], "boxchecked", "Notícias. Marcado." if mode == "detalhado" else "Notícias"),
                    ("toggle", "Ofertas", ["INPUT"], "boxunchecked", "Ofertas. Desmarcado." if mode == "detalhado" else "Ofertas"),
                ):
                    entries.clear()
                    reader.announce(dict(id=kind, kind=kind, text=label, tags=tags, checked=event=="boxchecked",
                                         inputType="checkbox" if kind=="toggle" else "submit"))
                    limit = time.monotonic() + 6
                    active = False
                    while time.monotonic() < limit:
                        speaking = ui.speaking()
                        if active and not speaking:
                            break
                        active |= speaking
                        ui.wait_input(5)
                    assert active and not ui.speaking(), label
                    done, = [at for at, name, data in entries if name == "cue_finished" and data["event"] == event]
                    accepted, = [at for at, name, data in entries if name == "audio_device" and data["accepted"]]
                    voice_at, = [at for at, name, data in entries if name == "message" and data["text"] == expected]
                    assert accepted < done <= voice_at
                    print("OK", mode, event, expected, flush=True)
        finally:
            queue.close()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        from desktop_gui import DesktopProcess, isolated_desktop
        with isolated_desktop() as desktop:
            child = DesktopProcess(desktop, [sys.argv[1], __file__], ROOT)
            try:
                result = child.wait(75)
                print(LOG.read_text(encoding="utf8"))
                sys.exit(result)
            finally:
                child.close()
    else:
        with LOG.open("w", encoding="utf8") as output:
            sys.stdout = sys.stderr = output
            try:
                exercise()
            except Exception:
                import traceback
                traceback.print_exc()
                sys.exit(1)
