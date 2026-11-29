$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot

$python = Join-Path $root "backend\.venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python)) {
    throw "Backend virtual environment not found: $python"
}

# OCR transport optimization
$env:PADDLEOCR_OPTIMIZE_TRANSPORT = "1"
$env:PADDLEOCR_FAST_SCAN_TRANSPORT = "1"
$env:PADDLEOCR_NORMALIZE_SCAN_PAGE_SIZE = "0"

# Disable optional supplemental geometry OCR
$env:QUIZPDF_REGISTERED_MARKS_SUPPLEMENTAL_OCR = "0"

Write-Host "========================================"
Write-Host "QuizPDF Backend"
Write-Host "Profile: Performance"
Write-Host "OCR transport optimization: enabled"
Write-Host "Fast scan transport: enabled"
Write-Host "Scan page normalization: disabled"
Write-Host "Supplemental OCR: disabled"
Write-Host "Server: http://127.0.0.1:8000"
Write-Host "========================================"

Push-Location $root

try {
    & $python -m uvicorn backend.network.secure_app:app `
        --host 127.0.0.1 `
        --port 8000 `
        --log-config backend/logging.json `
        --no-access-log

    $exitCode = $LASTEXITCODE
}
finally {
    Pop-Location
}

exit $exitCode