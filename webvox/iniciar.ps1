param(
    [Parameter(Position = 0)] [string] $Pagina,
    [string] $Chrome,
    [string] $Driver,
    [switch] $MostrarChrome,
    [switch] $OuvirSons,
    [switch] $PerfilChrome,
    [switch] $PrepararPerfilChrome,
    [string] $Registro,
    [string] $Dados = (Join-Path $env:LOCALAPPDATA 'WebvoxModerno'),
    [string] $Downloads,
    [string] $Buscador
)

$ErrorActionPreference = 'Stop'
$runtime = scoop prefix webvox-python-x86
if (-not $runtime -or -not (Test-Path -LiteralPath $runtime)) {
    throw 'Execute instalacao\instalar.ps1 para instalar o runtime DVCS.'
}

if (-not $Driver) {
    $driverDirectory = scoop prefix chromedriver
    if ($driverDirectory -and (Test-Path -LiteralPath $driverDirectory)) {
        $Driver = Join-Path $driverDirectory 'chromedriver.exe'
    }
}
if (-not $Chrome) {
    $Chrome = & (Join-Path $PSScriptRoot 'instalacao\localizar-chrome.ps1')
}
$runOptions = @()
if ($Dados) { $runOptions += @('--dados', $Dados) }
if ($Downloads) { $runOptions += @('--downloads', $Downloads) }
if ($Buscador) { $runOptions += @('--buscador', $Buscador) }
if ($Chrome) { $runOptions += @('--chrome', $Chrome) }
if ($Driver) { $runOptions += @('--driver', $Driver) }
if ($MostrarChrome) { $runOptions += '--mostrar-chrome' }
if ($OuvirSons) { $runOptions += '--ouvir-sons' }
if ($PerfilChrome) { $runOptions += '--perfil-chrome' }
if ($PrepararPerfilChrome) { $runOptions += '--preparar-perfil-chrome' }
if ($Registro) { $runOptions += @('--registro', $Registro) }
if ($Pagina) { $runOptions += @('--', $Pagina) }
$app = Join-Path $PSScriptRoot 'app.py'
& (Join-Path $runtime 'python.exe') $app @runOptions
exit $LASTEXITCODE
