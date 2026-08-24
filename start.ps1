# Start Auto-Post
Set-Location -LiteralPath "C:\auto-post"
if (-not (Test-Path "venv")) { python -m venv venv }
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Write-Host "Try: python automation\content_generator.py" -ForegroundColor Green
Write-Host "     python automation\meta_poster.py --post 'hello'" -ForegroundColor Green
Write-Host "     python automation\clip_poster.py --live" -ForegroundColor Green
