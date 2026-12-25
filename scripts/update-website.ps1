$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Push-Location $repo
try {
    if (-not (Test-Path personal-website/.git)) {
        git submodule update --init personal-website
        if ($LASTEXITCODE -ne 0) { throw 'Submodule initialization failed.' }
    }
    $changes = git -C personal-website status --porcelain
    if ($LASTEXITCODE -ne 0 -or $changes) { throw 'Website submodule has local changes. Save them before updating.' }
    git -C personal-website fetch origin master
    if ($LASTEXITCODE -ne 0) { throw 'Website fetch failed.' }
    $latest = git -C personal-website rev-parse origin/master
    if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve website revision.' }
    git -C personal-website checkout --detach $latest
    if ($LASTEXITCODE -ne 0) { throw 'Website checkout failed.' }
    $env:WEBSITE_REVISION = $latest
    $container = docker compose -f docker-compose.hosted.yml ps --status running -q gateway
    if ($LASTEXITCODE -ne 0) { throw 'Cannot check the running gateway.' }
    if ($container) {
        $metadata = docker inspect $container | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect the running gateway.' }
        if ($metadata.Config.Labels.'com.codesahib.website-revision' -eq $latest) {
            Write-Output "Website already deployed at $latest."
            return
        }
    }
    docker compose -f docker-compose.hosted.yml build gateway
    if ($LASTEXITCODE -ne 0) { throw 'Website build failed.' }
    docker compose -f docker-compose.hosted.yml up -d --no-build gateway
    if ($LASTEXITCODE -ne 0) { throw 'Gateway deployment failed.' }
} finally {
    Pop-Location
}
