param(
    [ValidateRange(1, 65535)]
    [int]$Port = 5000,
    [string]$Database = 'data/findjobs.sqlite'
)

$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    Write-Error '未找到项目虚拟环境。请先按 README.md 创建 .venv 并安装项目。'
    exit 1
}

Push-Location -LiteralPath $PSScriptRoot
try {
    & $python -m findjobs.cli --db $Database serve --port $Port
    $serverExitCode = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $serverExitCode
