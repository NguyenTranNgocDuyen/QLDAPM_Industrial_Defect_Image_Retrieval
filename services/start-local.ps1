param([string]$Python, [switch]$Demo)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
  if (!(Test-Path .env)) { throw 'Configure services/.env using npm run setup first.' }
  if (!(Test-Path node_modules)) { npm ci; if ($LASTEXITCODE) { throw 'npm ci failed' } }
  docker compose up -d --wait
  if ($LASTEXITCODE) { throw 'Docker Compose startup failed' }
  npm run build
  if ($LASTEXITCODE) { throw 'NestJS build failed' }
  if (!(Test-Path ../app/build/web/index.html)) {
    Push-Location ../app
    try {
      flutter build web --no-web-resources-cdn
      if ($LASTEXITCODE) { throw 'Flutter build failed' }
    } finally { Pop-Location }
  }
  if (!$Python) {
    $workerPython = Join-Path $PSScriptRoot '.local/worker-venv/Scripts/python.exe'
    $Python = if (Test-Path -LiteralPath $workerPython -PathType Leaf) { $workerPython } else { 'python' }
  }
  $env:DEFECT_PYTHON = (Get-Command $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
  if ($Demo) { node local.cjs demo } else { node local.cjs }
} finally { Pop-Location }
