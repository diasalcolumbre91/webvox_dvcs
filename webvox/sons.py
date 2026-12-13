"""Catálogo original, perfis de tags e reprodução Windows."""

from io import BytesIO
from pathlib import Path
import ctypes
import os
import struct
import time
import wave
import winsound

from audio_windows import LINK_BEEP, LINK_BEEP_RATE, clek_wave, compact_pcm, pcm_wave, prepend_link_beep
from voz import AudioSettings


NOTICE = {
    "button": "BUTTON", "boxchecked": "BOXCHECKED", "boxunchecked": "BOXUNCHECKED",
    "start": "WBINIC", "exit": "WBFIM", "address": "WBPAGTRA", "settings_open": "WBSETCNF",
    "cancel": "WBDESIST", "loading": "WBTRAPAG", "load_error": "WBPAGNAO",
    "contacting": "WBCONTAC", "unsupported_protocol": "WBSOHTTP",
    "cancel_loading": "WBCANCEL",
    "http_error": "WBNAOPAG", "http_reply": "WBMSGSRV",
    "http_authentication": "WBAUTENT", "http_authentication_rejected": "WBERRAUT",
    "http_account": "WBCONTA", "http_password": "WBSENHA",
    "no_reload_page": "WBSEMPAG",
    "no_page": "WBNAOCAR", "first": "WBINITXT", "last": "WBFIMTXT", "back": "WBVOLPAG",
    "page_end": "WBFIMPAG", "no_control": "WBNAOLNK", "no_back": "WBNAOVOL",
    "invalid": "WBCMDINV", "edit": "WBINTEXT", "password": "WBINPASS",
    "textarea": "WBCAMPOD", "textarea_edit": "WBPODEDI", "line_removed": "WBLINREM",
    "checkbox": "WBCHKBOX", "radio": "WBRADIO",
    "keep_checkmark": "WBPMARCA", "select_radio": "WBLIGA",
    "on": "WBLIGADO", "off": "WBDESLIG", "submit": "WBINSUBM", "reset": "WBINRSET",
    "form_submitting": "WMSUBMET",
    "form_reset": "WBRESTAD", "voice_original": "WBLEORIG", "voice_alternative": "WBLEALT",
    "frames": "WBFRAMES",
    "file": "WBINFILE", "select": "WBSELSET", "multi_select": "WBSEMULT",
    "option_on": "WBMARK", "option_off": "WBDMARK", "find_prompt": "WBQUALTX",
    "find_missing": "WBNAOACH", "edit_address": "WBEDIT", "confirm_exit": "WBCNFFIM",
    "local_file": "WBINFARQ", "missing_file": "WBARQNAO", "menu_choice": "WBQUALOP", "menu_invalid": "WBOPERR",
    "preferred_address": "WBEDPREF", "ok": "WBOK", "write_error": "WBERRGRD",
    "choose_catalog": "WBESCCAT", "catalog_name": "WBNOMCAT", "catalog_created": "WBCATCRI",
    "catalog_no_selection": "WBSEMCAT",
    "no_catalog": "WBCATNSL", "delete_confirm": "WBCNFEXC", "catalog_deleted": "WBFOIEXC",
    "empty_catalog": "WBSEMBMK", "browse_or_add": "WBFOLADI", "browse_catalog": "WBUSESET",
    "bookmark_removed": "WBBMKREM", "bookmark_address": "WBDIGPAG", "bookmark_comment": "WBCOMBMK",
    "save_text": "WBARQTXT", "save_original": "WBARQHTM", "save_filename": "WBNOMGRV",
    "edit_filename": "WBEDINOM", "existing_file": "WBJAEXI1", "overwrite_file": "WBJAEXI2",
    "replace_or_append": "WBREGRAV", "ask_references": "WBQUEREF", "text_write_error": "WBERRTXT",
    "text_disk_error": "WBERRDSK",
    "source_unavailable": "WBTRAAPA", "copied": "WBBLKCPY",
    "ftp_start": "WBMINFTP", "ftp_connect": "WBCNTFTP", "ftp_directory": "WBDIRFTP",
    "ftp_destination": "WBSELLOC", "ftp_failed": "WBNAOCON",
    "ftp_reply": "WBMSGSRV", "ftp_interrupted": "WBRECINT", "opening_editor": "WBABREDI",
    "editor_error": "WBERREDI", "external_open": "WBEXECAT", "external_error": "WBNAOEXE",
    "reader_error": "WBNAOLEV",
    "address_example": "WBAJU101", "address_example_url": "WBAJU102",
    "address_dosvox": "WBAJU103", "address_dosvox_url": "WBAJU104",
    "mail_format": "WBDIGOT", "mail_recipient": "WBPQUEM", "mail_subject": "WBCNFASU",
    "mail_new_subject": "WBDIGNVA", "mail_ask_subject": "WBASSCAR",
    "mail_yes_no": "WBSN", "mail_default_conversion": "WVCNVPDR", "mail_keep_default": "WBMANTPD",
    "mail_original": "WBENHTLM", "mail_edit": "WBDESEDI", "mail_sender": "WBSEUEND",
    "mail_confirm": "WBCNFENV", "mail_sending": "WBENVCAR", "mail_sent": "WBFIMENV",
    "mail_error": "WBERRENV", "mail_cancel": "WBOPCANC",
    "mail_draft_error": "WBCARNAO", "mail_server_rejected": "WBSRVNAO",
    "batch_missing": "WBVCNCRI", "batch_format": "WBORITXT", "batch_loading": "WBBUSGRV",
    "batch_first_saved": "WBOKGRAV", "batch_complete": "WBJACONS", "batch_nothing_saved": "WBNAOGRA",
    "catalog_count_begin": "WBCATEXI", "catalog_count_end": "WBCATLIS",
    "catalogs_empty": "WBCATVAZ", "catalog_first": "WBCATPRM", "catalog_last": "WBCATULT",
    "catalog_continue": "WBCNTSEL", "catalog_invalid": "WBOPINVS",
    "catalog_help": "WBOPCAT0", "catalog_help_delete": "WBOPCAT1", "catalog_help_create": "WBOPCAT2",
    "catalog_help_edit": "WBOPCA2", "catalog_help_count": "WBOPCAT3",
    "catalog_help_open": "WBOPCAT8", "catalog_help_arrows": "WBOPCAT9",
    "help_tab": "WVAJUN6", "help_backspace": "WVAJUN7",
    "help_paragraphs": "WVAJUN8", "help_inspect": "WVAJUN11", "inspect_type": "WBTIPO", "inspect_spell": "WBSOLET",
    "help_control_page_up": "WVAJUN9", "help_control_page_down": "WVAJUN10",
    "help_address": "WVAJUN12", "help_settings": "WVAJUN13", "help_find": "WVAJUN14",
    "help_progress": "WVAJUN15", "help_leave_reading": "WVAJUN19",
}


class SoundLibrary:
    def __init__(self, root, settings=AudioSettings()):
        self.root = Path(root)
        self.files = sorted(self.root.joinpath("som").rglob("*.wav"), key=lambda path: str(path).lower())
        self.lookup = {path.relative_to(self.root / "som").as_posix().lower(): path for path in self.files}
        self.aliases = {}
        notice_folder = self._configured_path(settings.notices, self.root / "som/Webvox")
        self.tag_folder = self._configured_path(settings.tags, self.root / "som/Somtags")
        self.notices = {path.stem.upper(): self._override(notice_folder / path.name, path)
                        for path in self.files if path.parent.name.lower() == "webvox"}
        self.notices.update({name.upper(): self.lookup[f"somtags/controles/{name}.wav"]
                             for name in ("button", "boxchecked", "boxunchecked")})
        if settings.letters:
            letters = Path(os.path.expandvars(settings.letters)).expanduser()
            for event, name in (("erase_left", "_apicpo"), ("erase_right", "_apfcpo"), ("erase_line", "_cpoapa")):
                path = letters / (name + ".wav")
                if path.is_file():
                    self.notices[event] = path
        self.profiles = {"normal": self._profile(settings.normal_tags, "Webtags.ini"),
                         "detalhado": self._profile(settings.detailed_tags, "Webtags2.ini"),
                         "texto": {}, "resumido": {}}

    def _configured_path(self, configured, fallback):
        return Path(os.path.expandvars(configured)).expanduser() if configured else fallback

    def _override(self, candidate, bundled):
        if candidate != bundled and candidate.is_file():
            if bundled is not None:
                self.aliases[candidate] = bundled
            return candidate
        return bundled

    def _profile(self, configured, filename):
        result = {}
        bundled = self.root / "config" / filename
        path = self._configured_path(configured, bundled)
        try:
            contents = path.read_text(encoding="cp1252", errors="replace")
        except OSError:
            contents = bundled.read_text(encoding="cp1252")
        for line in contents.splitlines():
            tag, separator, value = line.partition("=")
            if not separator or tag.lstrip().startswith((";", "#")) or not value.strip():
                continue
            name = value.strip().replace("\\", "/") + ".wav"
            if tag.strip().upper() == "A HREF" and name.casefold() == "detalhe/href.wav":
                name = "tchi.wav"
            relative = Path(name)
            if relative.anchor or ".." in relative.parts:
                continue
            sound = self._override(self.tag_folder / relative, self.lookup.get("somtags/" + name.lower()))
            if sound is not None:
                result.setdefault(tag.strip().upper(), []).append(sound)
        return result

    def relative(self, path):
        logical = self.aliases.get(path, path)
        return logical.relative_to(self.root).as_posix() if logical.is_relative_to(self.root) else str(logical)


class SoundPlayer:
    def __init__(self, library, trace, key_waiting=None, native=None, settings=AudioSettings(), cache_dir=None,
                 queue=None, wait_input=None):
        self.library = library
        self.trace = trace
        self.key_waiting = key_waiting
        self.native = native
        self.cache_dir = cache_dir
        self.queue = queue
        self.wait_input = wait_input
        self.recordings = {}
        self.samples = {}
        self.link_cues = {}
        self.native_names = {}
        self.async_sound = False
        self.click_samples = ctypes.create_string_buffer(clek_wave()) if queue else None
        self.copy_samples = ctypes.create_string_buffer(clek_wave(2)) if queue else None
        self.beep_samples = ctypes.create_string_buffer(pcm_wave(LINK_BEEP, 1, LINK_BEEP_RATE)) if queue else None
        self.configure(settings)

    def configure(self, settings):
        self.settings = settings
        self.recordings.clear()
        self.samples.clear()
        self.link_cues.clear()
        self.mode = settings.mode
        self.previous_profile = "normal" if self.mode == "texto" else self.mode

    def prepare_navigation_sounds(self):
        if not self.queue:
            return
        # Prepare gravações curtas antes que uma seta encontre a tag pela primeira vez.
        remaining = 1024 * 1024
        normal = self.library.profiles["normal"]
        links = set(normal.get("A HREF", ())) | set(normal.get("AREA HREF", ()))
        cues = [self.library.notices[key] for key in ("BUTTON", "BOXCHECKED", "BOXUNCHECKED", "WBPAGTRA", "WBQUALOP")]
        for path in dict.fromkeys([*cues, *(path for recordings in normal.values() for path in recordings)]):
            try:
                size = path.stat().st_size
                if size > remaining:
                    continue
                self._samples(path)
                remaining -= size
                if path in links:
                    self._link_cue(path)
            except (OSError, ValueError, wave.Error):
                continue
        self.queue.prepare(*self.link_cues.values(), self.beep_samples, *(data for data, _ in self.samples.values()))

    def play(self, path, event, interruptible=False):
        flags = winsound.SND_FILENAME | winsound.SND_NODEFAULT
        file = self.library.relative(path)
        try:
            native_name = self._native_name(path) if self.native and not (interruptible and self.queue) else None
            if interruptible and self.queue:
                interrupted = self._play_queued(path, event, file)
            elif native_name is not None:
                self.trace("audio_started", file=file, event=event, backend="DVCS")
                interrupted = self.native(native_name)
            elif interruptible and self.key_waiting:
                interrupted = self._play_until_key(self._winmm_path(path), flags, event, file)
            else:
                winsound.PlaySound(str(self._winmm_path(path)), flags | winsound.SND_SYNC)
                interrupted = False
        except (OSError, RuntimeError, ValueError, wave.Error) as error:
            self.trace("audio_error", file=file, event=event, error=str(error))
            return False
        self.trace("audio_interrupted" if interrupted else "audio", file=file, event=event)
        return True

    def _native_name(self, path):
        if path not in self.native_names:
            self.native_names[path] = self._prepare_native_name(path)
        return self.native_names[path]

    @staticmethod
    def _prepare_native_name(path):
        try:
            # A interface Pascal recebe até 255 bytes na página de código do Windows.
            absolute = path.resolve()
            if len(str(absolute).encode("mbcs")) <= 255:
                with wave.open(str(path), "rb") as source:
                    if source.getsampwidth() in (1, 2):
                        return str(absolute.with_suffix(""))
        except (UnicodeError, wave.Error):
            pass
        return None

    def _winmm_path(self, path):
        if not self.settings.fast or self.cache_dir is None:
            return path
        if path not in self.recordings:
            target = self.cache_dir / f"{len(self.recordings)}.wav"
            target.write_bytes(accelerated(path.read_bytes()))
            self.recordings[path] = target
        return self.recordings[path]

    def _samples(self, path):
        if path not in self.samples:
            ready = path.parent / "rapido" / path.name
            speed, compact = self.settings.fast, self.settings.compact
            if path.parent.name == "controles":
                speed = compact = False
            source = ready if compact and ready.is_file() else path
            try:
                prepared = compact_pcm(source, speed) if compact and source == path else None
            except wave.Error:
                prepared = None
            if prepared is None:
                data = source.read_bytes()
                duration = wav_duration(source)
                if speed:
                    data = accelerated(data)
                    duration /= 1.5
            else:
                data, duration = prepared
            self.samples[path] = ctypes.create_string_buffer(data), duration
        return self.samples[path]

    def _play_queued(self, path, event, file):
        data, duration = self._samples(path)
        return self._play_samples(data, duration, event, file=file)

    def _link_cue(self, path):
        if path not in self.link_cues:
            data, _ = self._samples(path)
            self.link_cues[path] = ctypes.create_string_buffer(prepend_link_beep(data.raw))
        return self.link_cues[path]

    def _play_samples(self, data, duration, event, **details):
        sequence = self.queue.submit(data, event=event, duration_cue=duration, **details)
        while not self.queue.played(sequence):
            if self.key_waiting and self.key_waiting():
                self.queue.submit(None)
                return True
            self.wait_input(3)
        self.trace("cue_finished", sequence=sequence, event=event)
        return False

    def _play_until_key(self, path, flags, event, file):
        duration = wav_duration(path)
        winsound.PlaySound(str(path), flags | winsound.SND_ASYNC)
        self.trace("audio_started", file=file, event=event, backend="WinMM")
        # Aguarde os quadros PCM e o início da reprodução no dispositivo.
        end = time.monotonic() + duration + 0.075
        while time.monotonic() < end:
            if self.key_waiting():
                winsound.PlaySound(None, 0)
                return True
            time.sleep(0.004)
        return False

    def notice(self, event, interruptible=False):
        path = self.library.notices.get(NOTICE.get(event, event))
        return bool(path) and self.play(path, event, interruptible)

    def tags(self, tags, *, link_beep=False):
        matches = [(tag, path) for tag in tags for path in self.library.profiles[self.mode].get(tag, ())]
        self.cancel_async()
        if link_beep and self.queue:
            duration = len(LINK_BEEP) / LINK_BEEP_RATE
            if len(matches) == 1:
                tag, path = matches[0]
                try:
                    samples = self._link_cue(path)
                    duration += self._samples(path)[1]
                except wave.Error:
                    pass
                except (OSError, ValueError) as error:
                    self.trace("audio_error", file=self.library.relative(path), event=f"tag:{self.mode}:{tag}", error=str(error))
                    matches = []
                else:
                    self._play_samples(samples, duration, f"tag:{self.mode}:{tag}",
                                       file=self.library.relative(path), link_beep=True)
                    return {tag}
            if self._play_samples(self.beep_samples, duration, "link_beep", link_beep=True):
                return set()
        played = set()
        for tag, path in matches:
            if self.play(path, f"tag:{self.mode}:{tag}", interruptible=True):
                played.add(tag)
            if self.key_waiting and self.key_waiting():
                break
        return played

    def quick_tags(self, tags):
        profile = self.library.profiles[self.mode]
        return self.mode in {"normal", "resumido"} and sum(len(profile.get(tag, ())) for tag in tags) <= 1

    def loading_beep(self):
        self._play_samples(self.beep_samples, len(LINK_BEEP) / LINK_BEEP_RATE, "loading_beep")

    def loading_click(self, enabled=None):
        if enabled is None:
            enabled = self.settings.loading_click
        if enabled and self.click_samples is not None:
            self._start_async(self.click_samples, "loading_click")

    def review_beep(self):
        self._start_async(self.beep_samples, "review_boundary")

    def copy_confirmation(self):
        if self.copy_samples is not None:
            self._start_async(self.copy_samples, "copy_link")

    def field_beep(self):
        self._play_samples(self.beep_samples, len(LINK_BEEP) / LINK_BEEP_RATE, "edit_boundary")

    def double_click(self, event):
        if self.copy_samples is None:
            return False
        with wave.open(BytesIO(self.copy_samples.raw), "rb") as source:
            duration = source.getnframes() / source.getframerate()
        return self._play_samples(self.copy_samples, duration, event)

    def _start_async(self, data, event, **details):
        self.queue.submit(data, event=event, **details)
        self.async_sound = True

    def cancel_async(self):
        if self.async_sound:
            self.queue.submit(None)
            self.async_sound = False

    def next_profile(self):
        names = ("normal", "detalhado", "resumido", "texto")
        if self.mode != "texto":
            self.previous_profile = self.mode
        self.mode = names[(names.index(self.mode) + 1) % len(names)] if self.mode in names else "normal"
        return self.mode

    def toggle_text_profile(self):
        if self.mode == "texto":
            self.mode = self.previous_profile
        else:
            self.previous_profile, self.mode = self.mode, "texto"
        return self.mode


def wav_duration(path):
    try:
        with wave.open(str(path), "rb") as source:
            return source.getnframes() / source.getframerate()
    except wave.Error:
        # A gravação Pucc usa ADPCM. O bloco fact informa o total de amostras.
        data = path.read_bytes()
        rate = frames = 0
        for name, offset, size in riff_chunks(data):
            if name == b"fmt " and size >= 8:
                rate = struct.unpack_from("<I", data, offset + 4)[0]
            elif name == b"fact" and size >= 4:
                frames = struct.unpack_from("<I", data, offset)[0]
            if rate and frames:
                return frames / rate
        raise wave.Error("Duração WAV indisponível.")


def riff_chunks(data):
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise wave.Error("Cabeçalho WAV inválido.")
    offset = 12
    while offset + 8 <= len(data):
        name, size = struct.unpack_from("<4sI", data, offset)
        start = offset + 8
        if start + size > len(data):
            break
        yield name, start, size
        offset = start + size + (size & 1)


def accelerated(contents):
    data = bytearray(contents)
    for name, offset, size in riff_chunks(data):
        if name == b"fmt " and size >= 16:
            rate, byte_rate = struct.unpack_from("<II", data, offset + 4)
            struct.pack_into("<II", data, offset + 4, rate * 3 // 2, byte_rate * 3 // 2)
            return bytes(data)
    raise wave.Error("Formato WAV indisponível.")

