#Requires -Version 7.0
[CmdletBinding()]
param(
    [ValidateSet('win-x64', 'win-arm64')]
    [string] $RuntimeIdentifier = 'win-x64',
    [string] $OutputDirectory
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if (-not $IsWindows) {
    throw 'Run this packaging script on Windows with PowerShell 7 and the .NET 10 SDK.'
}
$project = Join-Path $PSScriptRoot '../ArrowAnnotate.Windows/ArrowAnnotate.Windows.csproj'
if (-not (Test-Path -LiteralPath $project -PathType Leaf)) {
    throw "Missing app project: $project"
}
if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    $OutputDirectory = Join-Path $PSScriptRoot '../artifacts'
}
$destination = [System.IO.Path]::GetFullPath((Join-Path $OutputDirectory $RuntimeIdentifier))
$null = New-Item -ItemType Directory -Path $destination -Force
$work = [System.IO.Directory]::CreateTempSubdirectory('arrow-annotate-native-')

try {
    $publishDir = Join-Path $work.FullName 'publish'
    dotnet publish $project --configuration Release --runtime $RuntimeIdentifier --self-contained true --output $publishDir -p:PublishTrimmed=false -p:DebugType=None -p:DebugSymbols=false
    if ($LASTEXITCODE -ne 0) {
        throw "dotnet publish failed with exit code $LASTEXITCODE."
    }

    $executable = 'ArrowAnnotate.Windows.exe'
    foreach ($required in @($executable, 'ArrowAnnotate.Windows.runtimeconfig.json', 'coreclr.dll', 'PresentationFramework.dll')) {
        if (-not (Test-Path -LiteralPath (Join-Path $publishDir $required) -PathType Leaf)) {
            throw "Self-contained WPF output is missing $required."
        }
    }

    $archiveName = "Arrow-Annotate-Native-$RuntimeIdentifier.zip"
    $tempArchive = Join-Path $work.FullName $archiveName
    [System.IO.Compression.ZipFile]::CreateFromDirectory($publishDir, $tempArchive, [System.IO.Compression.CompressionLevel]::Optimal, $false)
    $archive = [System.IO.Compression.ZipFile]::OpenRead($tempArchive)
    try {
        $entry = $archive.GetEntry($executable)
        if ($null -eq $entry -or $entry.Length -le 0) {
            throw 'ZIP verification failed: root executable missing or empty.'
        }
        $stream = $entry.Open()
        try {
            $bytes = [System.IO.BinaryReader]::new($stream)
            $machine = 0
            # Verify the packed app host's PE header and architecture without installing or running it.
            if ($bytes.ReadUInt16() -ne 0x5A4D) { throw 'App host is not a PE executable.' }
            $null = $bytes.ReadBytes(58)
            $offset = $bytes.ReadInt32()
            if ($offset -lt 64 -or $offset -gt 1MB) { throw 'Invalid PE header offset.' }
            $null = $bytes.ReadBytes($offset - 64)
            if ($bytes.ReadUInt32() -ne 0x00004550) { throw 'Invalid PE signature.' }
            $machine = $bytes.ReadUInt16()
            $expected = if ($RuntimeIdentifier -eq 'win-x64') { 0x8664 } else { 0xAA64 }
            if ($machine -ne $expected) { throw "Packed executable architecture does not match $RuntimeIdentifier." }
        } finally {
            $stream.Dispose()
        }
    } finally {
        $archive.Dispose()
    }

    $finalArchive = Join-Path $destination $archiveName
    Copy-Item -LiteralPath $tempArchive -Destination $finalArchive -Force
    $hash = (Get-FileHash -LiteralPath $finalArchive -Algorithm SHA256).Hash.ToLowerInvariant()
    $checksum = Join-Path $destination 'SHA256SUMS.txt'
    "${hash}  ${archiveName}" | Set-Content -LiteralPath $checksum -Encoding ascii
    Write-Output "Portable unsigned test build: $finalArchive"
    Write-Output "SHA-256: $hash"
} finally {
    Remove-Item -LiteralPath $work.FullName -Recurse -Force
}
