param([switch] $Preparar)

$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
$research = Join-Path $project 'pesquisa'
New-Item -ItemType Directory -Path $research -Force | Out-Null

if ($Preparar) {
    $tools = @{ python = 'main/python'; uv = 'main/uv'; node = 'main/nodejs' }
    foreach ($name in $tools.Keys) {
        if (-not (Get-Command $name -ErrorAction SilentlyContinue)) {
            scoop install $tools[$name]
            if ($LASTEXITCODE -ne 0) { throw "A instalação de $name falhou." }
        }
    }
    uv pip install --target (Join-Path $research 'testdeps') 'coverage==7.18.0'
    if ($LASTEXITCODE -ne 0) { throw 'A instalação do Coverage.py falhou.' }
    npm install --prefix (Join-Path $research 'testdeps-js') --no-fund --no-audit --save-exact v8-to-istanbul@9.3.0 istanbul-lib-coverage@3.2.2
    if ($LASTEXITCODE -ne 0) { throw 'A instalação das ferramentas de cobertura JavaScript falhou.' }
}

$runtime = scoop prefix webvox-python-x86
if (-not $runtime -or -not (Test-Path -LiteralPath $runtime)) {
    throw 'Execute instalacao\instalar.ps1 antes da cobertura.'
}
python -X utf8 (Join-Path $PSScriptRoot 'medir_cobertura.py') (Join-Path $runtime 'python.exe')
exit $LASTEXITCODE
