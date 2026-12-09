$chromeRoots = @(
    [Environment]::GetFolderPath('ProgramFiles')
    [Environment]::GetFolderPath('ProgramFilesX86')
    [Environment]::GetFolderPath('LocalApplicationData')
)
foreach ($root in $chromeRoots) {
    if (-not $root) { continue }
    $path = Join-Path $root 'Google\Chrome\Application\chrome.exe'
    if (Test-Path -LiteralPath $path -PathType Leaf) { return $path }
}

if (Get-Command scoop -ErrorAction SilentlyContinue) {
    $chromePackage = scoop prefix googlechrome 2>$null 6>$null
    if ($chromePackage -and (Test-Path -LiteralPath $chromePackage -PathType Container)) {
        $path = Join-Path $chromePackage 'chrome.exe'
        if (Test-Path -LiteralPath $path -PathType Leaf) { return $path }
    }
}
