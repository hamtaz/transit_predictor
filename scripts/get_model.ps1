# Download model v2 from the GitHub release into data/models.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$url = "https://github.com/hamtaz/transit_predictor/releases/download/v0.1-model"
$models = Join-Path (Split-Path $PSScriptRoot) "data/models"
New-Item -ItemType Directory -Force $models | Out-Null
foreach ($line in Get-Content (Join-Path $PSScriptRoot "model.sha256")) {
    $expected, $file = -split $line
    $path = Join-Path $models $file
    Invoke-WebRequest "$url/$file" -OutFile "$path.part" -UseBasicParsing
    if ((Get-FileHash "$path.part" -Algorithm SHA256).Hash -ne $expected) {
        Remove-Item "$path.part"
        throw "wrong checksum for $file, deleted the download"
    }
    Move-Item -Force "$path.part" $path
    Write-Host "downloaded $file"
}
