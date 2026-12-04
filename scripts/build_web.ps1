# 构建前端 -> webapp/static/app
# 产物需要一并提交：CI 会重新构建并断言 git diff 为空
$ErrorActionPreference = 'Stop'
$frontend = Join-Path $PSScriptRoot '..\webapp\frontend'
Push-Location $frontend
try {
    if (-not (Test-Path 'node_modules')) {
        Write-Host '首次构建：npm ci ...'
        npm ci
    }
    Write-Host '类型检查 ...'
    npm run typecheck
    Write-Host '构建 ...'
    npm run build
    Write-Host ''
    Write-Host '完成。产物在 webapp\static\app，记得一起提交。'
} finally {
    Pop-Location
}