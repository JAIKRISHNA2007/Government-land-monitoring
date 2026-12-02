$ErrorActionPreference = 'Stop'
$base = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $base

if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64' -and $env:PROCESSOR_ARCHITEW6432 -ne 'AMD64') {
    throw 'This package requires 64-bit Windows on an x64 processor.'
}

function Assert-Hash([string] $Path, [string] $Expected) {
    if ((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $Expected) {
        throw "Checksum mismatch for $Path."
    }
}

$packageChecksums = Join-Path $base 'PACKAGE-SHA256SUMS.txt'
if (-not (Test-Path -LiteralPath $packageChecksums)) {
    throw 'Extract Landwatch-Presentation.zip before running the installer.'
}
Write-Host 'Checking application, data and model files...'
foreach ($line in Get-Content -LiteralPath $packageChecksums) {
    if ($line -notmatch '^([0-9a-f]{64})  ([a-zA-Z0-9_./ -]+)$') {
        throw 'Invalid presentation checksum manifest.'
    }
    $digest = $Matches[1]
    $relative = $Matches[2]
    if ($relative.StartsWith('/') -or ($relative.Split('/') -contains '..')) {
        throw 'Unsafe path in the presentation checksum manifest.'
    }
    Assert-Hash (Join-Path $base $relative) $digest
}

$runtime = Join-Path $base '.landwatch-runtime'
$python = Join-Path $runtime 'python\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $spec = Get-Content -LiteralPath (Join-Path $base 'windows-dependencies.json') -Raw | ConvertFrom-Json
    $assembly = Join-Path $base ('.windows-staging-' + [Guid]::NewGuid().ToString('N'))
    New-Item -Path $assembly -ItemType Directory | Out-Null
    try {
        $joined = Join-Path $assembly 'dependencies.zip'
        $stream = [System.IO.File]::Create($joined)
        try {
            foreach ($part in $spec.parts) {
                if ($part.name -notmatch '^Landwatch-Windows-Dependencies\.zip\.\d{3}$') {
                    throw 'Invalid Windows dependency part name.'
                }
                $file = Join-Path $base $part.name
                if (-not (Test-Path -LiteralPath $file)) {
                    $file = Join-Path (Split-Path $base -Parent) $part.name
                }
                if (-not (Test-Path -LiteralPath $file)) {
                    throw "Missing $($part.name). Keep all Windows dependency parts beside the presentation ZIP or in its extracted folder."
                }
                Assert-Hash $file $part.sha256
                $inputStream = [System.IO.File]::OpenRead($file)
                try { $inputStream.CopyTo($stream) } finally { $inputStream.Dispose() }
            }
        } finally {
            $stream.Dispose()
        }
        Assert-Hash $joined $spec.sha256
        Write-Host 'Extracting bundled Python and Windows wheels...'
        $files = Join-Path $assembly 'files'
        Expand-Archive -LiteralPath $joined -DestinationPath $files
        if (-not (Test-Path -LiteralPath (Join-Path $files 'python\python.exe'))) {
            throw 'The dependency archive has no Windows Python runtime.'
        }
        if (Test-Path -LiteralPath $runtime) {
            throw 'Move the existing incomplete .landwatch-runtime directory aside and rerun setup.'
        }
        Move-Item -LiteralPath $files -Destination $runtime
    } finally {
        Remove-Item -LiteralPath $assembly -Recurse -Force
    }
}

$venv = Join-Path $base '.venv'
$applicationPython = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $applicationPython)) {
    & $python -I -m venv --copies $venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
}

$wheels = Join-Path $runtime 'wheelhouse'
$requirements = Join-Path $runtime 'requirements-windows.txt'
Write-Host 'Installing pinned dependencies without internet access...'
& $applicationPython -I -m pip --isolated --disable-pip-version-check install --no-index --no-deps --only-binary ':all:' --require-hashes --find-links $wheels -r $requirements
if ($LASTEXITCODE -ne 0) { throw 'Could not install the bundled dependencies.' }
& $applicationPython -I -m pip --isolated --disable-pip-version-check check
if ($LASTEXITCODE -ne 0) { throw 'Installed dependency validation failed.' }

$env:PYTHONPATH = Join-Path $base 'src'
$env:PYTHONNOUSERSITE = '1'
& $applicationPython -m landwatch.cli doctor --config configs/amone.yaml
if ($LASTEXITCODE -ne 0) { throw 'Landwatch doctor did not pass.' }
