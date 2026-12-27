# Creates nine practice databases on your own PostgreSQL. Made-up data only.
# Run:  powershell -ExecutionPolicy Bypass -File testbeds\load_all.ps1
# It DELETES and recreates only the databases whose names start with sv_ .
$ErrorActionPreference = "Stop"
$bin = "C:\Program Files\PostgreSQL\16\bin"
$secure = Read-Host "Password for the postgres user" -AsSecureString
$env:PGPASSWORD = [System.Net.NetworkCredential]::new("", $secure).Password
try {
  Get-ChildItem "$PSScriptRoot\0*.sql" | Sort-Object Name | ForEach-Object {
    $db = "sv_" + ($_.BaseName -replace '^\d+_', '')
    & "$bin\dropdb.exe" -h localhost -U postgres --if-exists $db
    if ($LASTEXITCODE) { throw "Could not drop $db" }
    & "$bin\createdb.exe" -h localhost -U postgres $db
    if ($LASTEXITCODE) { throw "Could not create $db" }
    & "$bin\psql.exe" -h localhost -U postgres -d $db -q -v ON_ERROR_STOP=1 -f $_.FullName
    if ($LASTEXITCODE) { throw "Loading $($_.Name) failed" }
    Write-Host "OK  $db"
  }
} finally { Remove-Item Env:PGPASSWORD }
