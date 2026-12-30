# Creates DB + app user using MYSQL_ROOT_PASSWORD and DB_* from backend/.env
$ErrorActionPreference = "Stop"
$envFile = Join-Path $PSScriptRoot "..\.env"
$vars = @{}
Get-Content $envFile | Where-Object { $_ -match '^\s*[^#].*=' } | ForEach-Object {
    $k, $v = $_ -split '=', 2; $vars[$k.Trim()] = $v.Trim()
}
$mysql = "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"
$sql = @"
CREATE DATABASE IF NOT EXISTS $($vars.DB_NAME) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '$($vars.DB_USER)'@'localhost' IDENTIFIED BY '$($vars.DB_PASSWORD)';
GRANT ALL PRIVILEGES ON $($vars.DB_NAME).* TO '$($vars.DB_USER)'@'localhost';
GRANT ALL PRIVILEGES ON test_$($vars.DB_NAME).* TO '$($vars.DB_USER)'@'localhost';
FLUSH PRIVILEGES;
"@
$env:MYSQL_PWD = $vars.MYSQL_ROOT_PASSWORD
$sql | & $mysql -u root
Remove-Item Env:MYSQL_PWD
Write-Host "DB ready."
