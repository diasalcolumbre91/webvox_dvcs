"""Monta a distribuição Windows portátil e o instalador do Webvox."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest
import json
import os
from pathlib import Path
import py_compile
from shutil import copy2, copyfileobj, copytree, rmtree
import struct
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory, mkdtemp
from urllib.request import urlopen
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "instalacao"
RESEARCH = ROOT / "pesquisa"
DOWNLOADS = RESEARCH / "downloads"
DIST = ROOT / "dist"
PORTABLE_ZIP = "Webvox-portatil-x86.zip"
CHROME_DOWNLOAD = "https://storage.googleapis.com/chrome-for-testing-public"
WEBVIEW2_SDK_VERSION = "1.0.4370.26"
WEBVIEW2_SDK_SHA256 = "1c0dacac84b70109b3fd42f90c53a0ba942abc3a87590d7a4e0ccd86e4a06cf4"


def digest(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def pe_i386(path):
    with path.open("rb") as file:
        if file.read(2) != b"MZ":
            return False
        file.seek(0x3C)
        offset, = struct.unpack("<I", file.read(4))
        file.seek(offset)
        return file.read(6) == b"PE\0\0\x4c\x01"


def checked_download(product, version, expected):
    uri = f"{CHROME_DOWNLOAD}/{version}/win32/{product}-win32.zip"
    archive = DOWNLOADS / f"{product}-{version}-win32.zip"
    return download_verified(uri, archive, expected)


def download_verified(uri, archive, expected):
    if archive.exists() and digest(archive) == expected:
        return archive
    with NamedTemporaryFile(dir=archive.parent, prefix=archive.stem + "-", delete=False) as file:
        partial = Path(file.name)
    try:
        with urlopen(uri, timeout=45) as response, partial.open("wb") as file:
            copyfileobj(response, file)
        if digest(partial) != expected:
            raise RuntimeError(f"Hash divergente para {archive.name}.")
        partial.replace(archive)
    finally:
        partial.unlink(missing_ok=True)
    return archive


def unpack(archive, target):
    with ZipFile(archive) as package:
        for name in package.namelist():
            if not (target / name).resolve().is_relative_to(target.resolve()):
                raise RuntimeError(f"Caminho inesperado no ZIP {archive.name}.")
        package.extractall(target)


def compile_app(stage):
    cache = stage.parent / "bytecode"
    cache.mkdir()
    with ZipFile(stage / "webvox.pyz", "w", ZIP_DEFLATED) as application:
        for source in sorted(ROOT.glob("*.py")):
            name = "__main__.pyc" if source.name == "app.py" else source.stem + ".pyc"
            compiled = cache / name
            py_compile.compile(str(source), cfile=str(compiled), dfile=source.name, doraise=True)
            application.write(compiled, name)
    vendor = stage / "vendor" / "dvcs"
    vendor.mkdir(parents=True)
    original = ROOT / "vendor" / "dvcs"
    for name in ("_dvcs.pyd", "LICENSE.txt", "manual.txt", "instrucoes-basicas-dll.txt"):
        copy2(original / name, vendor)
    py_compile.compile(str(original / "dvcs.py"), cfile=str(vendor / "dvcs.pyc"), dfile="dvcs.py", doraise=True)
    copy2(ROOT / "vendor/websocket_client-1.9.2-py3-none-any.whl", stage / "vendor")


def copy_runtime(stage):
    runtime = Path(sys.executable).resolve().parent
    destination = stage / "runtime"
    destination.mkdir()
    for source in runtime.iterdir():
        if source.suffix.lower() in {".dll", ".pyd", "._pth", ".zip", ".cat"} or source.name in {
            "pythonw.exe", "LICENSE.txt",
        }:
            copy2(source, destination)


def compile_google_host(archive, destination, work, *, symbols=False):
    sdk = work / "webview2-sdk"
    unpack(archive, sdk)
    destination.mkdir(parents=True)
    assemblies = sdk / "lib/net462"
    core = assemblies / "Microsoft.Web.WebView2.Core.dll"
    forms = assemblies / "Microsoft.Web.WebView2.WinForms.dll"
    loader = sdk / "runtimes/win-x86/native/WebView2Loader.dll"
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework/v4.0.30319/csc.exe"
    executable = destination / "GoogleWebView.exe"
    debug = ["/debug:full"] if symbols else []
    subprocess.run([compiler, "/nologo", "/platform:x86", "/target:exe", f"/out:{executable}",
                    *debug,
                    "/reference:System.Web.Extensions.dll", f"/reference:{core}", f"/reference:{forms}",
                    SETUP / "GoogleWebView.cs", SETUP / "WebViewFrameProtocol.cs", SETUP / "WebViewAuthentication.cs"], check=True)
    for dependency in (core, forms, loader, sdk / "LICENSE.txt", sdk / "NOTICE.txt"):
        copy2(dependency, destination)
    for binary in (executable, loader):
        if not pe_i386(binary):
            raise RuntimeError(f"O binário precisa ser x86. Arquivo {binary.name}.")


def assemble(stage, go, archives, webview_sdk):
    stage.mkdir()
    for directory in ("config", "som", "docs"):
        copytree(ROOT / directory, stage / directory)
    for name in ("README.md", "status.txt", "pagina.js", "midia.js"):
        copy2(ROOT / name, stage)
    copy_runtime(stage)
    compile_app(stage)
    browser = stage / "navegador"
    for archive in archives:
        unpack(archive, browser)
    compile_google_host(webview_sdk, browser / "google", stage.parent)
    subprocess.run([go, "build", "-trimpath", "-ldflags=-H=windowsgui -s -w",
                    "-o", str(stage / "Webvox.exe"), str(SETUP / "lancador.go")],
                   env={**os.environ, "GOOS": "windows", "GOARCH": "386", "CGO_ENABLED": "0"}, check=True)
    binaries = [stage / "Webvox.exe", stage / "runtime/pythonw.exe", stage / "vendor/dvcs/_dvcs.pyd"]
    if archives:
        copy2(SETUP / "chrome-for-testing-win32.json", stage / "docs")
        binaries.extend((browser / "chrome-win32/chrome.exe", browser / "chromedriver-win32/chromedriver.exe"))
    for path in binaries:
        if not pe_i386(path):
            raise RuntimeError(f"O binário precisa ser x86. Arquivo {path.name}.")
    wavs = list((ROOT / "som").rglob("*.wav"))
    if len(wavs) != 243 or any(digest(path) != digest(stage / path.relative_to(ROOT)) for path in wavs):
        raise RuntimeError("Os WAV do pacote divergiram dos originais.")
    print("Aplicativo x86 com 243 WAV.", flush=True)


def zip_portable(stage, archive):
    guide = ROOT / "docs" / "Como pesquisar no Google.txt"
    with ZipFile(archive, "w", ZIP_DEFLATED) as package:
        for path in sorted(stage.rglob("*")):
            if path.is_file():
                package.write(path, path.relative_to(stage.parent))
        if guide.is_file():
            package.write(guide, guide.name)


def publish(stage, installer, archive):
    DIST.mkdir(exist_ok=True)
    # Guarde a versão anterior enquanto ainda for necessário reverter a troca.
    if not DIST.resolve().is_relative_to(ROOT.resolve()) or not RESEARCH.resolve().is_relative_to(ROOT.resolve()):
        raise RuntimeError("Diretório de publicação fora do projeto.")
    portable = DIST / "Webvox"
    executable = DIST / "Webvox-Setup.exe"
    zip_target = DIST / PORTABLE_ZIP
    previous = [path for path in (portable, executable, zip_target, DIST / "webvox-moderno.zip",
                                  *DIST.glob("Webvox-atualizado-*")) if path.exists()]
    for path in previous:
        if not path.resolve().is_relative_to(DIST.resolve()):
            raise RuntimeError("Distribuição anterior fora de dist.")
    backup = Path(mkdtemp(prefix="distribuicao-anterior-", dir=RESEARCH)) if previous else None
    moved = []
    new = []
    try:
        for path in previous:
            try:
                path.rename(backup / path.name)
            except PermissionError as error:
                if error.winerror not in (5, 32):
                    raise
                # O Windows impede mover uma distribuição em uso. Publique ao lado dela.
                suffix = uuid4().hex[:8]
                if path == portable:
                    portable = DIST / f"Webvox-atualizado-{suffix}"
                elif path == executable:
                    executable = DIST / f"Webvox-Setup-{suffix}.exe"
                elif path == zip_target:
                    zip_target = DIST / f"Webvox-portatil-x86-{suffix}.zip"
                print(f"O Windows reteve a distribuição anterior em {path}.", flush=True)
            else:
                moved.append(path)
        for source, target in ((stage, portable), (installer, executable), (archive, zip_target)):
            source.rename(target)
            new.append((source, target))
        installer_digest = digest(executable)
    except OSError:
        for source, target in reversed(new):
            target.rename(source)
        for path in reversed(moved):
            (backup / path.name).rename(path)
        if backup is not None:
            backup.rmdir()
        raise
    if backup is not None:
        try:
            rmtree(backup)
        except OSError as error:
            print(f"O Windows reteve os arquivos temporários em {backup}. {error}", flush=True)
    print(executable)
    print(portable / "Webvox.exe")
    print(zip_target)
    print(f"SHA-256 do instalador: {installer_digest}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--go", default="go")
    parser.add_argument("--iscc", required=True)
    parser.add_argument("--incluir-chrome", action="store_true", help="incluir o Chrome for Testing e o ChromeDriver")
    options = parser.parse_args()
    if struct.calcsize("P") != 4:
        parser.error("Empacote com o CPython x86 por instalacao/empacotar-exe.ps1.")
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    sdk_package = f"microsoft.web.webview2.{WEBVIEW2_SDK_VERSION}.nupkg"
    sdk_url = f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{WEBVIEW2_SDK_VERSION}/{sdk_package}"
    with ThreadPoolExecutor(max_workers=3) as executor:
        sdk_future = executor.submit(download_verified, sdk_url, DOWNLOADS / sdk_package, WEBVIEW2_SDK_SHA256)
        archives = []
        if options.incluir_chrome:
            manifest = json.loads((SETUP / "chrome-for-testing-win32.json").read_text(encoding="utf-8"))
            futures = [executor.submit(checked_download, product, manifest["version"], expected)
                       for product, expected in manifest["files"].items()]
            archives = [future.result() for future in futures]
            print(f"O pacote inclui o Chrome for Testing e o ChromeDriver {manifest['version']}.", flush=True)
        webview_sdk = sdk_future.result()
    with TemporaryDirectory(prefix="montagem-exe-", dir=RESEARCH) as work:
        work = Path(work)
        portable = work / "Webvox"
        archive = work / PORTABLE_ZIP
        assemble(portable, options.go, archives, webview_sdk)
        with ThreadPoolExecutor(max_workers=1) as executor:
            zip_task = executor.submit(zip_portable, portable, archive)
            subprocess.run([options.iscc, "--quiet-progress", f"--define=SourceRoot={portable}",
                            f"--output-dir={work}", str(SETUP / "webvox.iss")], check=True)
            zip_task.result()
        publish(portable, work / "Webvox-Setup.exe", archive)


if __name__ == "__main__":
    main()
