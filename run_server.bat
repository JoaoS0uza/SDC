@echo off
chcp 65001 >nul
title SNF Compras Server

:: ============================================================
::  run_server.bat
::  Inicia o servidor SNF Compras com venv ativado
::  Uso: run_server.bat
:: ============================================================

:: Navega para a pasta do script
pushd "%~dp0"

echo [DIR] %CD%

:: Ativa venv
if exist "venv\Scripts\activate.bat" (
    call venv\Scripts\activate.bat
    echo [OK] venv ativado
) else (
    echo [ERRO] venv não encontrado.
    echo        Execute primeiro: python -m venv venv
    pause
    exit /b 1
)

:: Cria pasta de logs
if not exist "logs" mkdir logs

:: Info
echo.
echo ========================================
echo   SNF Compras Server v2.0.0
echo ========================================
echo   URL:    http://0.0.0.0:8000
echo   Health: http://localhost:8000/api/health
echo   Ctrl+C para parar
echo.

:: Sobe o servidor
uvicorn server.main:app --host 0.0.0.0 --port 8000 --reload

popd
