$ErrorActionPreference = "Stop"

$repositories = @(
    @{ Owner = "pallets"; Name = "flask"; Branch = "main" },
    @{ Owner = "pytest-dev"; Name = "pytest"; Branch = "main" },
    @{ Owner = "pallets"; Name = "click"; Branch = "main" },
    @{ Owner = "encode"; Name = "httpx"; Branch = "master" },
    @{ Owner = "pydantic"; Name = "pydantic"; Branch = "main" },
    @{ Owner = "psf"; Name = "requests"; Branch = "main" },
    @{ Owner = "python"; Name = "mypy"; Branch = "master" },
    @{ Owner = "celery"; Name = "celery"; Branch = "main" }
)

foreach ($repo in $repositories) {
    $ownerDir = Join-Path ".\data\repositories" $repo.Owner
    $destination = Join-Path $ownerDir $repo.Name
    New-Item -ItemType Directory -Force -Path $ownerDir | Out-Null

    if (Test-Path (Join-Path $destination ".git")) {
        Write-Host "Already cloned: $($repo.Owner)/$($repo.Name)"
        continue
    }

    if (Test-Path $destination) {
        throw "Destination exists but is not a Git repository: $destination. Rename or remove it before cloning."
    }

    $url = "https://github.com/$($repo.Owner)/$($repo.Name).git"
    Write-Host "Cloning $($repo.Owner)/$($repo.Name) ..."
    git clone --depth 1 --branch $repo.Branch $url $destination
    if ($LASTEXITCODE -ne 0) {
        throw "git clone failed for $($repo.Owner)/$($repo.Name)"
    }
}

Write-Host "All benchmark repositories are present."
