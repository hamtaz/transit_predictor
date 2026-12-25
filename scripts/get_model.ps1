# Download model v2 from the GitHub release into data/models.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$url = "https://github.com/hamtaz/transit_predictor/releases/download/v0.1-model"
$models = Join-Path (Split-Path $PSScriptRoot) "data/models"
New-Item -ItemType Directory -Force $models | Out-Null
foreach ($file in "model_v2.txt", "model_v2_categories.json") {
    $path = Join-Path $models $file
    Invoke-WebRequest "$url/$file" -OutFile "$path.part" -UseBasicParsing
    Move-Item -Force "$path.part" $path
    Write-Host "downloaded $file"
}
