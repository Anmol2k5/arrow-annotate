[CmdletBinding()]
param(
    [string] $Version
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$appDir = Join-Path $root 'dist/ArrowAnnotate'
if (-not (Test-Path (Join-Path $appDir 'ArrowAnnotate.exe'))) {
    throw 'Build ArrowAnnotate.exe with PyInstaller before packaging the installer.'
}

if (-not $Version) {
    $Version = python -c "import sys, tomllib; print(tomllib.load(open(sys.argv[1], 'rb'))['project']['version'])" (Join-Path $root 'pyproject.toml')
    if ($LASTEXITCODE -ne 0) { throw 'Could not read the Arrow version.' }
}
if ($Version -notmatch '^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$') {
    throw "Version '$Version' must be a semantic version."
}

$vpkVersion = '1.2.161'
$toolDir = Join-Path $root "build/velopack-tools/$vpkVersion"
$vpk = Join-Path $toolDir 'vpk.exe'
if (-not (Test-Path $vpk)) {
    dotnet tool install vpk --tool-path $toolDir --version $vpkVersion
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the Velopack packaging tool.' }
}

$releaseDir = Join-Path $root 'dist/velopack'
$installerDir = Join-Path $root 'dist/installer'
# Arrow handles installer callbacks directly in main.py. Packaging uses its
# self-contained PyInstaller folder and needs no Velopack application SDK.
& $vpk pack --packId ArrowAnnotate.Windows --packVersion $Version --packDir $appDir `
    --mainExe ArrowAnnotate.exe --packTitle 'Arrow Annotate' --packAuthors 'Arrow Annotate' `
    --runtime win-x64 --framework vcredist143-x64 --channel win-x64 `
    --shortcuts 'Desktop,StartMenuRoot' --skipVeloAppCheck -o $releaseDir
if ($LASTEXITCODE -ne 0) { throw 'Could not package the Arrow Windows installer.' }

$installers = @(Get-ChildItem $releaseDir -Filter '*-Setup.exe' -File)
if ($installers.Count -ne 1) { throw 'Expected exactly one Windows Setup executable.' }
New-Item -ItemType Directory -Path $installerDir -Force | Out-Null
$target = Join-Path $installerDir 'ArrowAnnotate-Setup.exe'
Copy-Item -LiteralPath $installers[0].FullName -Destination $target -Force
Write-Host "Built $target"
