@echo off
chcp 65001 >nul
title SNF Consulta de PCs

:: ============================================================
::  run.bat
::  Wrapper para iniciar o cliente SNF (venv ou python direto)
::  v2.0.0-beta.2 - 2026-08-14
:: ============================================================

echo [INFO] SNF Compras Client v2.0.0-beta.2
echo [INFO] Limpando cache Python...
for /r "%~dp0" %%d in (__pycache__) do @if exist "%%d" rd /s /q "%%d" 2>nul
for /r "%~dp0" %%f in (*.pyc) do @if exist "%%f" del /f "%%f" 2>nul
echo [INFO] Cache limpo.

set "APP_DIR=%~dp0client"
set "PYTHON_EXE=python"

:: Verifica se existe venv na pasta do script
if exist "%~dp0venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"
    echo [INFO] Usando Python do venv
) else (
    echo [INFO] Usando Python do sistema
)

:: Verifica se PyQt6 esta instalado
%PYTHON_EXE% -c "import PyQt6" 2>nul
if errorlevel 1 (
    echo [ERRO] PyQt6 não encontrado.
    echo Instale as dependências: %PYTHON_EXE% -m pip install PyQt6 requests
    pause
    exit /b 1
)

:: Inicia o aplicativo
echo [INFO] Iniciando SNF Consulta de PCs...
cd /d "%~dp0"
%PYTHON_EXE% -m client %*

if errorlevel 1 (
    echo.
    echo [ERRO] O aplicativo encerrou com erro.
    pause
)
