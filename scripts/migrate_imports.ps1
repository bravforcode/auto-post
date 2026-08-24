# Rewrite app.* imports -> backend.app.* across backend/ (one-shot migration)
$ErrorActionPreference = "Stop"
$hits = @{
    "from backend.app.models.content_engine"          = "from backend.models.content_engine"
    "from backend.app.models.user"                    = "from backend.models.user"
    "from backend.app.schemas.content_engine"         = "from backend.models.schemas_content_engine"
    "from backend.app.services.content_engine_service"= "from backend.content_engine_service"
    "from backend.app.services.vector_search"         = "from backend.app.services.vector_search"
    "from backend.app.models.opportunity"             = "from backend.models.opportunity"
}
# vector_search stays under backend.app.services (shim lives there)
$hits.Remove("from backend.app.services.vector_search")

$flipped = 0
Get-ChildItem "backend" -Recurse -Filter *.py | ForEach-Object {
    $t = Get-Content $_.FullName -Raw -Encoding utf8
    $new = [regex]::Replace($t, '(\s*from\s+)app\.', '$1backend.app.')
    foreach ($k in $hits.Keys) { $new = $new.Replace($k, $hits[$k]) }
    if ($new -ne $t) {
        Set-Content -LiteralPath $_.FullName -Value $new -Encoding utf8 -NoNewline
        $flipped++
        Write-Output ("rewrote: " + $_.FullName.Replace("C:\auto-post\", ""))
    }
}
Write-Output "files rewritten: $flipped"
$remaining = (Select-String -Path "backend\*.py","backend\*\*.py","backend\*\*\*.py","backend\*\*\*\*.py" -Pattern 'from app\.|import app\.' -SimpleMatch:$false | Measure-Object).Count
Write-Output "remaining 'app.' imports: $remaining"
