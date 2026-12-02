# 一键跑测试 + 端到端演示
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
python -m pytest
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
python -m syncguard demo --job jobs/outpatient_diag.yaml --rows 20000