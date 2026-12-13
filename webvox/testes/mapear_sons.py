"""Extrai referências a todos os WAV da edição 6.4 para auditoria."""

import argparse
from collections import defaultdict
import csv
import hashlib
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apresentacao import MENU_OPTIONS
from sons import NOTICE, SoundLibrary
from voz import CONFIG_RECORDINGS


PASCAL_TOKENS = re.compile(r"'(?:''|[^'])*'|\{[^}]*\}|\(\*.*?\*\)|//[^\n]*", re.S)
MESSAGES = re.compile(
    r"\b(mensagem|pegaTextoMensagem|sintSom|existeArqSom|formCampo(?:Int|Bool)?)\s*\(\s*'([\w]+)'",
    re.I,
)
TEXT = re.compile(r"\bnomeArq\s*=\s*'([\w]+)'\s+then\s+s\s*:=\s*'((?:''|[^'])*)'", re.I)
PROFILES = (("normal", "Webtags.ini"), ("detalhado", "Webtags2.ini"))


def without_comments(source):
    return PASCAL_TOKENS.sub(lambda m: m[0] if m[0].startswith("'") else
                            "".join("\n" if char == "\n" else " " for char in m[0]), source)


def legacy_references(source_dir):
    active = defaultdict(list)
    other = defaultdict(list)
    for path in sorted(source_dir.iterdir()):
        if path.suffix.lower() not in (".pas", ".dpr"):
            continue
        source = path.read_text(encoding="cp1252", errors="replace")
        code = without_comments(source)
        for match in MESSAGES.finditer(code):
            target = active if match[1].lower() in ("mensagem", "sintsom", "formcampo",
                                                    "formcampoint", "formcampobool") else other
            line = source.count("\n", 0, match.start()) + 1
            target[match[2].upper()].append(f"{path.name}:{line} {match[1]}")
        for match in MESSAGES.finditer(source):
            if code[match.start():match.end()] != match[0]:
                line = source.count("\n", 0, match.start()) + 1
                other[match[2].upper()].append(f"{path.name}:{line} chamada comentada")
    return active, other


def legacy_tags(profile_dir, library):
    references = defaultdict(list)
    for profile, filename in PROFILES:
        for number, line in enumerate((profile_dir / filename).read_text(encoding="cp1252").splitlines(), 1):
            if not line or not line[0].isascii() or not (line[0].isalpha() or line[0] == "/"):
                continue
            tag, separator, name = line.partition("=")
            if separator and name.strip():
                key = "somtags/" + name.strip().replace("\\", "/").casefold() + ".wav"
                path = library.lookup[key]
                references[path].append(f"{profile}: {tag.strip().upper()} ({filename}:{number})")
    return references


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legado", type=Path, default=ROOT / "pesquisa" / "legado")
    parser.add_argument("--csv", type=Path, default=ROOT / "docs" / "mapa-sons.csv")
    args = parser.parse_args()
    library = SoundLibrary(ROOT)
    sources = args.legado / "Fontes" / "WEBVOX"
    active, other = legacy_references(sources)
    original_tags = legacy_tags(args.legado / "iniOriginal", library)
    message_source = (sources / "webmsg.pas").read_text(encoding="cp1252")
    messages = {match[1].upper(): (match[2].replace("''", "'"), message_source.count("\n", 0, match.start()) + 1)
                for match in TEXT.finditer(message_source)}
    hashes = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in library.files}
    duplicates = defaultdict(list)
    for path, digest in hashes.items():
        duplicates[digest].append(path)
    tags_by_path = defaultdict(list)
    for profile, tags in library.profiles.items():
        for tag, paths in tags.items():
            for path in paths:
                tags_by_path[path].append(f"{profile}: {tag}")
    implemented = defaultdict(list)
    for event, filename in NOTICE.items():
        if event not in {"edit", "textarea", "textarea_edit", "password", "file", "keep_checkmark",
                         "select_radio", "checkbox", "on", "off"}:
            implemented[filename].append(event)
    for field, filename in CONFIG_RECORDINGS.items():
        implemented[filename].append(f"configuração de {field}")
    for number in range(1, 6):
        implemented[f"WVAJUN{number}"].append("ajuda de leitura")
    for _, code, _ in MENU_OPTIONS:
        implemented[code].append("menu e ajuda")
    for code in ("WBAJU01", "WBAJU19"):
        implemented[code].append("ajuda do menu")

    with args.csv.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(("arquivo", "evento_legado", "texto_legado", "outros_indicios",
                         "wav_identicos", "reproducao_moderna", "situacao"))
        for path in library.files:
            tag_events = tags_by_path[path]
            is_message = path.parent.name.lower() in {"webvox", "controles"}
            code = path.stem.upper() if is_message else ""
            runtime = implemented[code] or tag_events
            references = active[code] or original_tags[path]
            text, text_line = messages.get(code, ("", 0))
            identical = [other_path for other_path in duplicates[hashes[path]] if other_path != path]
            hints = list(other[code])
            for copy in identical:
                if original_tags[copy]:
                    hints.append("Mesmos bytes de " + library.relative(copy) + ", associado a " +
                                 ", ".join(original_tags[copy]))
            if runtime:
                status = "Evento ligado e reprodução disponível no catálogo"
            elif references:
                status = "Evento legado identificado, reprodução disponível no catálogo"
            elif hints and all(hint.endswith("pegaTextoMensagem") for hint in hints):
                status = "Uso legado apenas como texto, reprodução disponível no catálogo"
            elif hints and all(hint.endswith("chamada comentada") for hint in hints):
                status = "Chamada desativada no legado, reprodução disponível no catálogo"
            else:
                status = "Pendente: evento ativo não confirmado, reprodução disponível no catálogo"
                if text_line:
                    hints.append(f"webmsg.pas:{text_line} define o texto em pegaTextoMensagem, sem chamada localizada")
                elif not is_message:
                    hints.append("Arquivo ausente das associações de Webtags.ini e Webtags2.ini originais")
            writer.writerow((library.relative(path), " | ".join(references), text,
                             " | ".join(hints), " | ".join(map(library.relative, identical)),
                             " | ".join(runtime) if runtime else "Catálogo", status))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
