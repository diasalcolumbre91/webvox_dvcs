"""Preferências de leitura, rede e arquivos do dosvox.ini."""

from ipaddress import IPv6Address
import os
from pathlib import Path
import re

from voz import ini_enabled


DEFAULT_HTTP_LANGUAGE = "pt-BR,pt;q=0.9,en;q=0.8"
LANGUAGE_RANGE = r"(?:[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*|\*)"
LANGUAGE_WEIGHT = r"(?:[ \t]*;[ \t]*[qQ]=(?:0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?))?"
HTTP_LANGUAGE = re.compile(LANGUAGE_RANGE + LANGUAGE_WEIGHT)


HOME_PAGE = "PAGINAINICIAL"
READING_FIELDS = (
    (HOME_PAGE, "Página inicial", 255, ""),
    ("MARGEADOR", "Margeador em caracteres, zero desativa", 9, "0"),
)


def home_page(read):
    return read("WEBVOX", HOME_PAGE).strip()


def save_home_page(read, write, address):
    previous = home_page(read)
    write("WEBVOX", HOME_PAGE, address)
    # sintGravaAmbiente não devolve o resultado da escrita do Windows.
    saved = home_page(read)
    if saved != address:
        if saved != previous:
            write("WEBVOX", HOME_PAGE, previous)
        raise OSError("Não foi possível gravar a página inicial no dosvox.ini.")


def reading_margin(read):
    value = read("WEBVOX", "MARGEADOR").strip()
    return int(value) if value.isdecimal() and len(value) <= 9 else 0


FILE_FIELDS = (
    ("COMPROXY", "Usar proxy HTTP, S ou N", 1, "N"),
    ("ENDERPROXY", "Endereço do proxy", 128, ""),
    ("PORTAPROXY", "Porta do proxy", 5, "80"),
    ("SITESSEMPROXY", "Arquivo de sites sem proxy", 255, ""),
    ("ACCEPTLANGUAGE", "Idiomas pedidos aos sites", 255, DEFAULT_HTTP_LANGUAGE),
    ("EDITOR", "Editor de textos", 255, ""),
    ("ARQBUSCADOR", "Arquivo de páginas do Buscador", 255, ""),
    ("DIRBUSCADOR", "Diretório do Buscador", 255, ""),
    ("DIRDOWNLOAD", "Diretório de downloads", 255, "*DOWNLOADS"),
)


def normalize_http_language(value):
    value = value.strip(" \t")
    if not value:
        return DEFAULT_HTTP_LANGUAGE
    ranges = [part.strip(" \t") for part in value.split(",")]
    if len(value) > 255 or not all(HTTP_LANGUAGE.fullmatch(part) for part in ranges):
        raise ValueError("Confira os idiomas pedidos aos sites. Exemplo pt-BR,pt;q=0.9,en;q=0.8.")
    return ",".join(ranges)


def request_language(read, announce):
    try:
        return normalize_http_language(read("WEBVOX", "ACCEPTLANGUAGE"))
    except ValueError as error:
        announce(str(error))
        return DEFAULT_HTTP_LANGUAGE


def expand_path(value):
    return os.path.expandvars(value.strip().strip('"'))


def editor_command(read):
    return (expand_path(read("WEBVOX", "EDITOR")) or expand_path(read("DOSVOX", "MINIED"))
            or "notepad.exe")


def proxy_endpoint(host, port):
    try:
        if ":" in host:
            host = f"[{IPv6Address(host.removeprefix('[').removesuffix(']'))}]"
        else:
            host = host.encode("idna").decode("ascii")
            if not re.fullmatch(r"[\w-]+(?:\.[\w-]+)*\.?", host, re.ASCII):
                raise ValueError
        number = int(port or "80")
        if not 1 <= number <= 65535:
            raise ValueError
    except ValueError as error:
        raise ValueError("Confira o endereço e a porta do proxy HTTP.") from error
    return f"{host}:{number}"


def proxy_capability(read, directory, announce):
    if not ini_enabled(read("WEBVOX", "COMPROXY")):
        return None
    try:
        endpoint = proxy_endpoint(read("WEBVOX", "ENDERPROXY").strip(), read("WEBVOX", "PORTAPROXY").strip())
    except ValueError as error:
        announce(f"{error} Usando a configuração de rede do Windows.")
        return None
    bypass_file = expand_path(read("WEBVOX", "SITESSEMPROXY"))
    capability = {"proxyType": "manual", "httpProxy": endpoint, "sslProxy": endpoint}
    if bypass_file:
        try:
            data = (directory / Path(bypass_file).expanduser()).read_bytes()
            try:
                lines = data.decode("utf-8-sig").splitlines()
            except UnicodeDecodeError:
                lines = data.decode("cp1252").splitlines()
            capability["noProxy"] = [line for raw in lines if (line := raw.strip()) and
                                     not line.startswith((";", "#", "["))]
        except (OSError, ValueError):
            announce("Não foi possível ler o arquivo de sites sem proxy.")
    return capability
