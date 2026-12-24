# 一键跑测试 + 端到端演示
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
python -m pytest
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
# PG 环境变量放到 pytest 之后再加载，避免 CI/本机默认把会改写演示库的 PG 测试跑起来
if (Test-Path .\local_env.ps1) { . .\local_env.ps1 }
python -m syncguard demo --job examples/jobs/outpatient_diag_pg.yaml --rows 20000