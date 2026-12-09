$ErrorActionPreference = 'Stop'

if (-not (Get-Command scoop -ErrorAction SilentlyContinue)) {
    throw 'Instale o Scoop e execute este script novamente.'
}

$manifest = Join-Path $PSScriptRoot 'webvox-python-x86.json'
if (-not (scoop prefix webvox-python-x86 2>$null | Where-Object { Test-Path -LiteralPath $_ })) {
    scoop install $manifest
    if ($LASTEXITCODE -ne 0) { throw 'A instalação do Python x86 falhou.' }
}

if (-not (& (Join-Path $PSScriptRoot 'localizar-chrome.ps1'))) {
    if (-not (scoop bucket list | Where-Object Name -eq 'extras')) {
        scoop bucket add extras
        if ($LASTEXITCODE -ne 0) { throw 'Não consegui adicionar o bucket extras do Scoop.' }
    }
    scoop install extras/googlechrome
    if ($LASTEXITCODE -ne 0) { throw 'A instalação do Google Chrome falhou.' }
}

if (-not (scoop prefix chromedriver 2>$null | Where-Object { Test-Path -LiteralPath $_ })) {
    scoop install main/chromedriver
    if ($LASTEXITCODE -ne 0) { throw 'A instalação do ChromeDriver falhou.' }
} else {
    scoop update chromedriver
    if ($LASTEXITCODE -ne 0) { throw 'A atualização do ChromeDriver falhou.' }
}
