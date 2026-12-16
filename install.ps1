# ============================================================
#  install.ps1
#  Instalador do Cliente SNF Consulta de PCs
#  Execute como Administrador ou com permissão de escrita
# ============================================================

#requires -Version 5.1

param(
    [string]$InstallDir = "$env:LOCALAPPDATA\SNF_ConsultaPCs\Client",
    [string]$ServerConfigPath = "Z:\PURCHASES\001 - PURCHASE ORDERS\App\server_config.json",
    [switch]$SkipDeps,
    [switch]$CreateShortcut,
    [switch]$DevMode
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$AppName      = "SNF Consulta de PCs"
$Version      = "2.0.0"
$PythonMinVer = [version]"3.10.0"

function Write-Header($text) {
    Write-Host "`n========================================" -ForegroundColor Cyan
    Write-Host "  $text" -ForegroundColor Cyan
    Write-Host "========================================" -ForegroundColor Cyan
}

function Write-Ok($text)  { Write-Host "  [OK] $text" -ForegroundColor Green }
function Write-Warn($text){ Write-Host "  [WARN] $text" -ForegroundColor Yellow }
function Write-Err($text) { Write-Host "  [ERR] $text" -ForegroundColor Red }

# --------------------------------------------------------------
#  1. VERIFICAR PYTHON
# --------------------------------------------------------------
Write-Header "Verificando Python"

$pythonExe = $null
$pythonCmd = Get-Command "python" -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    $pythonCmd = Get-Command "python3" -ErrorAction SilentlyContinue
}

if ($pythonCmd) {
    $pyVersionStr = & $pythonCmd.Source --version 2>&1
    if ($pyVersionStr -match "(\d+\.\d+\.\d+)") {
        $pyVersion = [version]$matches[1]
        if ($pyVersion -ge $PythonMinVer) {
            $pythonExe = $pythonCmd.Source
            Write-Ok "Python $pyVersion encontrado em: $pythonExe"
        } else {
            Write-Err "Python $pyVersion é muito antigo. Requerido >= $PythonMinVer"
            exit 1
        }
    }
}

if (-not $pythonExe) {
    Write-Err "Python não encontrado. Instale Python 3.10+ de https://python.org"
    Write-Host "`nDica: marque 'Add Python to PATH' durante a instalação." -ForegroundColor Yellow
    exit 1
}

# --------------------------------------------------------------
#  2. CRIAR DIRETÓRIOS
# --------------------------------------------------------------
Write-Header "Criando estrutura de diretórios"

$dirs = @(
    $InstallDir,
    "$InstallDir\logs",
    "$InstallDir\Database",
    "$InstallDir\assets"
)
foreach ($d in $dirs) {
    New-Item -ItemType Directory -Path $d -Force | Out-Null
    Write-Ok $d
}

# --------------------------------------------------------------
#  3. COPIAR ARQUIVOS DO CLIENTE
# --------------------------------------------------------------
Write-Header "Copiando arquivos do cliente"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition
$SourceClient = Join-Path $ScriptDir "client"

if (-not (Test-Path $SourceClient)) {
    Write-Err "Diretório 'client' não encontrado em: $ScriptDir"
    Write-Host "Certifique-se de que os arquivos fonte estão na mesma pasta deste script." -ForegroundColor Yellow
    exit 1
}

# Cópia recursivamente
Copy-Item -Path "$SourceClient\*" -Destination $InstallDir -Recurse -Force
Write-Ok "Arquivos copiados para $InstallDir"

# --------------------------------------------------------------
#  4. INSTALAR DEPENDÊNCIAS
# --------------------------------------------------------------
if (-not $SkipDeps) {
    Write-Header "Instalando dependências Python"

    $requirements = @(
        "PyQt6>=6.5.0",
        "requests>=2.28.0"
    )

    # Cria requirements.txt temporário
    $reqFile = "$env:TEMP\snf_requirements.txt"
    $requirements | Set-Content $reqFile

    try {
        & $pythonExe -m pip install --upgrade pip | Out-Null
        & $pythonExe -m pip install -r $reqFile --quiet
        Write-Ok "Dependências instaladas com sucesso"
    } catch {
        Write-Err "Falha ao instalar dependências: $_"
        exit 1
    } finally {
        Remove-Item $reqFile -ErrorAction SilentlyContinue
    }
} else {
    Write-Warn "Instalação de dependências pulada (--SkipDeps)"
}

# --------------------------------------------------------------
#  5. CONFIGURAR SERVIDOR (server_config.json)
# --------------------------------------------------------------
Write-Header "Configurando servidor"

if (Test-Path $ServerConfigPath) {
    Write-Ok "server_config.json já existe em: $ServerConfigPath"
} else {
    Write-Warn "server_config.json não encontrado em: $ServerConfigPath"
    Write-Host "`nCriando template..." -ForegroundColor Yellow

    $serverConfig = @{
        server_ip   = "192.168.1.100"
        port        = 8000
        description = "Servidor SNF Compras — ajuste o IP conforme sua rede"
    } | ConvertTo-Json -Depth 3

    $serverDir = Split-Path -Parent $ServerConfigPath
    if (-not (Test-Path $serverDir)) {
        New-Item -ItemType Directory -Path $serverDir -Force | Out-Null
    }

    $serverConfig | Set-Content -Path $ServerConfigPath -Encoding UTF8
    Write-Ok "Template criado: $ServerConfigPath"
    Write-Host "  Edite o arquivo e ajuste o IP do servidor antes de usar." -ForegroundColor Yellow
}

# --------------------------------------------------------------
#  6. CRIAR ATALHOS
# --------------------------------------------------------------
if ($CreateShortcut -or -not $DevMode) {
    Write-Header "Criando atalhos"

    $WshShell = New-Object -ComObject WScript.Shell

    # Atalho no Desktop
    $desktopPath = [Environment]::GetFolderPath("Desktop")
    $shortcut = $WshShell.CreateShortcut("$desktopPath\$AppName.lnk")
    $shortcut.TargetPath = $pythonExe
    $shortcut.Arguments = "-m client"
    $shortcut.WorkingDirectory = $InstallDir
    $shortcut.IconLocation = "$InstallDir\assets\icon.ico,0"
    $shortcut.Description = "$AppName v$Version"
    $shortcut.Save()
    Write-Ok "Atalho criado: Desktop\$AppName.lnk"

    # Atalho no Menu Iniciar
    $startMenuPath = [Environment]::GetFolderPath("StartMenu")
    $appFolder = "$startMenuPath\$AppName"
    New-Item -ItemType Directory -Path $appFolder -Force | Out-Null
    $shortcut2 = $WshShell.CreateShortcut("$appFolder\$AppName.lnk")
    $shortcut2.TargetPath = $pythonExe
    $shortcut2.Arguments = "-m client"
    $shortcut2.WorkingDirectory = $InstallDir
    $shortcut2.IconLocation = "$InstallDir\assets\icon.ico,0"
    $shortcut2.Description = "$AppName v$Version"
    $shortcut2.Save()
    Write-Ok "Atalho criado: Menu Iniciar\$AppName\$AppName.lnk"

    # Script de desinstalacao
    $uninstallScript = @"
# Desinstalador SNF Consulta de PCs
Write-Host "Removendo $AppName..." -ForegroundColor Yellow
Remove-Item -Path "$InstallDir" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -Path "$desktopPath\$AppName.lnk" -Force -ErrorAction SilentlyContinue
Remove-Item -Path "$appFolder" -Recurse -Force -ErrorAction SilentlyContinue
Write-Host "Desinstalacao concluida." -ForegroundColor Green
pause
"@
    $uninstallScript | Set-Content -Path "$appFolder\Desinstalar.ps1" -Encoding UTF8
    Write-Ok "Script de desinstalacao criado"
}

# --------------------------------------------------------------
#  7. REGISTRO DO WINDOWS (Opcional)
# --------------------------------------------------------------
Write-Header "Registrando aplicativo"

$regPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SNF_ConsultaPCs"
if (-not (Test-Path $regPath)) {
    New-Item -Path $regPath -Force | Out-Null
}
Set-ItemProperty -Path $regPath -Name "DisplayName"     -Value $AppName
Set-ItemProperty -Path $regPath -Name "DisplayVersion"  -Value $Version
Set-ItemProperty -Path $regPath -Name "Publisher"       -Value "TI Flopam do Brasil"
Set-ItemProperty -Path $regPath -Name "InstallLocation" -Value $InstallDir
Set-ItemProperty -Path $regPath -Name "UninstallString" -Value "powershell.exe -ExecutionPolicy Bypass -File `"$appFolder\Desinstalar.ps1`""
Write-Ok "Registro do Windows atualizado"

# --------------------------------------------------------------
#  8. TESTE DE IMPORTAÇÃO
# --------------------------------------------------------------
Write-Header "Testando instalação"

try {
    Push-Location $InstallDir
    $testOutput = & $pythonExe -c "import client; print('OK:', client.__version__)" 2>&1
    Pop-Location
    if ($testOutput -match "OK") {
        Write-Ok "Importação do pacote 'client' bem-sucedida ($testOutput)"
    } else {
        Write-Warn "Teste de importação retornou: $testOutput"
    }
} catch {
    Write-Warn "Teste de importação falhou: $_"
}

# --------------------------------------------------------------
#  RESUMO
# --------------------------------------------------------------
Write-Header "Instalação Concluida"

Write-Host "  Aplicativo:  $AppName v$Version" -ForegroundColor White
Write-Host "  Instalado em: $InstallDir" -ForegroundColor White
Write-Host "  Python:       $pythonExe" -ForegroundColor White
Write-Host "  Logs:         $InstallDir\logs\app.log" -ForegroundColor White
Write-Host "  Config:       $ServerConfigPath" -ForegroundColor White
Write-Host ""
Write-Host "  Para iniciar:" -ForegroundColor Cyan
Write-Host "    - Duplo-clique no atalho da Area de Trabalho" -ForegroundColor Gray
Write-Host "    - Ou execute: cd `"$InstallDir`"; python -m client" -ForegroundColor Gray
Write-Host ""
Write-Host "  Para desinstalar:" -ForegroundColor Cyan
Write-Host "    - Execute: $appFolder\Desinstalar.ps1" -ForegroundColor Gray
Write-Host ""

if ($DevMode) {
    Write-Warn "Modo de desenvolvimento ativado. Atalhos não foram criados."
}

pause
