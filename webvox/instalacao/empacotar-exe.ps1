param([switch] $Preparar, [switch] $IncluirChrome)

$ErrorActionPreference = 'Stop'
if ($Preparar) {
    if (-not (Get-Command go -ErrorAction SilentlyContinue)) {
        scoop install main/go
        if ($LASTEXITCODE -ne 0) { throw 'Falha ao instalar Go.' }
    }
    $currentInno = scoop prefix inno-setup 2>$null
    if (-not $currentInno -or -not (Test-Path -LiteralPath (Join-Path $currentInno 'ISCC.exe'))) {
        scoop install extras/inno-setup
        if ($LASTEXITCODE -ne 0) { throw 'Falha ao instalar Inno Setup.' }
    }
    $runtime = scoop prefix webvox-python-x86
    if (-not $runtime -or -not (Test-Path -LiteralPath $runtime)) {
        scoop install (Join-Path $PSScriptRoot 'webvox-python-x86.json')
        if ($LASTEXITCODE -ne 0) { throw 'Falha ao instalar o CPython x86.' }
    }
}

$runtime = scoop prefix webvox-python-x86
$compiler = scoop prefix inno-setup
$go = Get-Command go -ErrorAction SilentlyContinue
if (-not $go -or -not $runtime -or -not $compiler) {
    throw 'Instale as ferramentas de compilação executando empacotar-exe.ps1 -Preparar.'
}
$builder = Join-Path (Split-Path $PSScriptRoot -Parent) 'testes/empacotar.py'
$options = if ($IncluirChrome) { @('--incluir-chrome') } else { @() }
& (Join-Path $runtime 'python.exe') -X utf8 $builder --go $go.Source --iscc (Join-Path $compiler 'ISCC.exe') @options
exit $LASTEXITCODE
