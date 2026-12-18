[CmdletBinding()]
param(
    [ValidateSet('win-x64')][string] $RuntimeIdentifier = 'win-x64',
    [Parameter(Mandatory)][string] $OutputDirectory,
    [Parameter(Mandatory)][string] $PortableZip,
    [ValidatePattern('^\d+\.\d+\.\d+(\.\d+)?$')][string] $AppVersion = '0.1.0',
    [switch] $SmokeInstall
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if (!$IsWindows) { throw 'Inno Setup requires Windows.' }
if ($SmokeInstall -and $env:GITHUB_ACTIONS -ne 'true') {
    throw 'SmokeInstall is reserved for disposable GitHub Actions runners.'
}
$root = Split-Path -Parent $PSScriptRoot
$out = [IO.Path]::GetFullPath($OutputDirectory)
New-Item -ItemType Directory -Force -Path $out | Out-Null
$stage = Join-Path ([IO.Path]::GetTempPath()) ("arrow-native-installer-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stage | Out-Null

function Invoke-CheckedProcess([string] $Exe, [string[]] $Arguments) {
    $p = Start-Process -FilePath $Exe -ArgumentList $Arguments -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "Process failed ($($p.ExitCode)): $Exe" }
}

try {
    $inno = Join-Path $stage 'Inno'
    $compiler = Join-Path $inno 'ISCC.exe'
    $dist = Join-Path $stage 'publish'
    $toolInstaller = Join-Path $stage 'innosetup-6.4.3.exe'
    $url = 'https://github.com/jrsoftware/issrc/releases/download/is-6_4_3/innosetup-6.4.3.exe'
    Invoke-WebRequest -Uri $url -OutFile $toolInstaller
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $toolInstaller).Hash -ine 'f3c42116542c4cc57263c5ba6c4feabfc49fe771f2f98a79d2f7628b8762723b') {
        throw 'Pinned Inno Setup SHA-256 mismatch.'
    }
    $auth = Get-AuthenticodeSignature -FilePath $toolInstaller
    if ($auth.Status -ne 'Valid' -or $auth.SignerCertificate.Subject -notmatch 'CN=Pyrsys B\.V\.(,|$)') {
        throw 'Pinned Inno Setup publisher signature is not valid.'
    }
    Invoke-CheckedProcess $toolInstaller @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/CURRENTUSER',"/DIR=`"$inno`"")
    Expand-Archive -LiteralPath $PortableZip -DestinationPath $dist
    if (!(Test-Path -LiteralPath (Join-Path $dist 'ArrowAnnotate.Windows.exe') -PathType Leaf)) {
        throw 'The portable ZIP does not contain the app at its root.'
    }
    $source = Join-Path $root 'packaging\arrow-annotate-native.iss'
    & $compiler "/DSourceDir=$dist" "/DOutputDir=$out" "/DAppVersion=$AppVersion" $source
    if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compilation failed.' }
    $setup = Join-Path $out 'Arrow-Annotate-Native-Setup-x64.exe'
    if (!(Test-Path -LiteralPath $setup -PathType Leaf)) { throw 'Setup executable missing.' }

    if ($SmokeInstall) {
        $install = Join-Path $stage 'installed'
        $data = Join-Path $env:LOCALAPPDATA 'ArrowAnnotateNative'
        if (Test-Path -LiteralPath $data) { throw 'Smoke install expects a clean disposable runner.' }
        New-Item -ItemType Directory -Path $data | Out-Null
        $marker = Join-Path $data 'install-preservation-fixture.txt'
        Set-Content -LiteralPath $marker -Value 'arrow-native-install-fixture' -NoNewline
        try {
            $flags = @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/CURRENTUSER',"/DIR=`"$install`"")
            Invoke-CheckedProcess $setup $flags
            $exe = Join-Path $install 'ArrowAnnotate.Windows.exe'
            Invoke-CheckedProcess $exe @('--smoke-test')
            Invoke-CheckedProcess $setup $flags
            Invoke-CheckedProcess $exe @('--smoke-test')
            $uninstall = Join-Path $install 'unins000.exe'
            Invoke-CheckedProcess $uninstall @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART')
            if (Test-Path -LiteralPath $exe) { throw 'Uninstall left the application executable behind.' }
            if ((Get-Content -LiteralPath $marker -Raw) -cne 'arrow-native-install-fixture') {
                throw 'Install, reinstall or uninstall changed the capture store fixture.'
            }
        } finally {
            Remove-Item -LiteralPath $marker -ErrorAction SilentlyContinue
            if ((Test-Path -LiteralPath $data) -and @(Get-ChildItem -LiteralPath $data -Force).Count -eq 0) {
                Remove-Item -LiteralPath $data
            }
        }
    }

    $digest = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash.ToLowerInvariant()
    "$digest  $(Split-Path -Leaf $setup)" | Set-Content -LiteralPath (Join-Path $out 'SETUP-SHA256.txt') -Encoding ascii
} finally {
    Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
}
