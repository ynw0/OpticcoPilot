param(
    [switch]$FullIntegration
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

function Invoke-Step {
    param(
        [string]$Name,
        [scriptblock]$Command
    )
    Write-Host ""
    Write-Host "== $Name =="
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "$Name failed with exit code $LASTEXITCODE"
    }
}

Invoke-Step "Compile source" {
    python -m compileall -f src
}

Invoke-Step "Non-optical fallback/error tests" {
    python -m pytest `
        tests\unit\test_lens_ops_error_paths.py `
        tests\unit\test_aperture_selection.py `
        tests\unit\test_requirements_edge_cases.py `
        tests\unit\test_starting_point_selection.py `
        tests\unit\test_agent_fallback_edges.py `
        tests\unit\test_report_agent.py `
        tests\unit\test_review_agent.py `
        tests\unit\test_knowledge_source_filter.py `
        tests\unit\test_knowledge_agent.py `
        tests\unit\test_optimization_agent.py `
        tests\unit\test_chat_pipeline.py `
        tests\unit\test_api_degraded_results.py `
        tests\unit\test_enums.py `
        tests\unit\test_tool_schemas.py `
        -q -o addopts=
}

if ($FullIntegration) {
    Invoke-Step "All real ZOS-API integration tests" {
        python -m pytest tests\integration -q -m integration
    }
}
else {
    Invoke-Step "Critical real ZOS-API integration tests" {
        python -m pytest `
            tests\integration\test_real_analysis_suite.py `
            tests\integration\test_analysis_explain.py `
            tests\integration\test_aperture_selection_real.py `
            tests\integration\test_knowledge_agent_real.py `
            tests\integration\test_mvp_cooke_triplet.py `
            tests\integration\test_mvp_wide_angle.py `
            -q
    }
}

Write-Host ""
Write-Host "Local CI completed successfully."
