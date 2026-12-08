<#
.SYNOPSIS
  Build the expense-tracker image and push it to Docker Hub.

.DESCRIPTION
  Tags the image as <repo>:<version> and <repo>:latest. The version is read from
  pyproject.toml unless you pass -Version. Run `docker login` once beforehand.

.EXAMPLE
  ./scripts/push-dockerhub.ps1
  ./scripts/push-dockerhub.ps1 -Version 1.1.0
  ./scripts/push-dockerhub.ps1 -Platforms linux/amd64,linux/arm64
#>
param(
    [string]$Repository = "edwinjacson/expense-tracker",
    [string]$Version,
    # Leave empty for a normal single-platform build. Give a list to build multi-arch with buildx.
    [string]$Platforms = ""
)

# Not "Stop": Windows PowerShell 5.1 treats docker progress on stderr as an error. Failures are caught via $LASTEXITCODE below.
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not $Version) {
    $match = Select-String -Path "pyproject.toml" -Pattern '^version\s*=\s*"([^"]+)"' | Select-Object -First 1
    if (-not $match) { throw "Could not read the version from pyproject.toml; pass -Version." }
    $Version = $match.Matches[0].Groups[1].Value
}

$versionTag = "${Repository}:${Version}"
$latestTag  = "${Repository}:latest"
Write-Host "Building $versionTag and $latestTag" -ForegroundColor Cyan

if ($Platforms) {
    # Multi-arch: buildx builds and pushes in one step.
    docker buildx build --platform $Platforms --build-arg "VERSION=$Version" -t $versionTag -t $latestTag --push .
    if ($LASTEXITCODE -ne 0) { throw "buildx build/push failed." }
} else {
    docker build --build-arg "VERSION=$Version" -t $versionTag -t $latestTag .
    if ($LASTEXITCODE -ne 0) { throw "docker build failed." }
    foreach ($tag in @($versionTag, $latestTag)) {
        docker push $tag
        if ($LASTEXITCODE -ne 0) { throw "docker push $tag failed. Run 'docker login' and try again." }
    }
}

Write-Host "Pushed: https://hub.docker.com/r/$Repository/tags" -ForegroundColor Green
