@echo off
chcp 65001 > nul
title Установка библиотек для main

:ask
cls
echo ============================================================
echo  Установить библиотеки для main?
echo ============================================================
echo.
set /p "choice=Напишите 0 если нет и 1 если да: "

if "%choice%"=="0" goto cancel
if "%choice%"=="1" goto install
goto ask

:cancel
echo.
echo Хорошо, если понадоблюсь — просто запустите меня заново.
echo.
pause
exit /b 0

:install
echo.
echo [INFO] Проверка наличия Python...
python --version > nul 2>&1
if errorlevel 1 (
    echo [ОШИБКА] Python не найден в системе! Сначала установите Python.
    echo.
    pause
    exit /b 1
)

:: Определяем путь к main.py (рядом с батником или в папке py)
set "TARGET_PY="
if exist "%~dp0main.py" set "TARGET_PY=%~dp0main.py"
if "%TARGET_PY%"=="" if exist "%~dp0py\main.py" set "TARGET_PY=%~dp0py\main.py"

:: Базовые библиотеки для компиляции в EXE + автопоиск всех импортов внутри main.py
set "LIBS=pyinstaller cx_Freeze"
if not "%TARGET_PY%"=="" (
    for /f "delims=" %%L in ('python -c "import ast, sys; std = getattr(sys, 'stdlib_module_names', set()); m = {'cv2':'opencv-python','PIL':'Pillow','bs4':'beautifulsoup4','yaml':'PyYAML','dotenv':'python-dotenv','sklearn':'scikit-learn','telebot':'pyTelegramBotAPI','telegram':'python-telegram-bot','discord':'discord.py','win32api':'pywin32','fitz':'PyMuPDF','docx':'python-docx','Crypto':'pycryptodome','yt_dlp':'yt-dlp'}; tree = ast.parse(open(r'%TARGET_PY%', encoding='utf-8', errors='ignore').read()); pkgs = {n.names[0].name.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.Import)} | {n.module.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module}; print(' '.join(sorted({m.get(p, p) for p in pkgs if p not in std and p != '__future__'})))" 2^>nul') do (
        if not "%%L"=="" set "LIBS=!LIBS! %%L"
    )
)

setlocal enabledelayedexpansion
set "FAILED="

echo.
echo [INFO] Список библиотек для установки: !LIBS!
echo ============================================================

for %%P in (!LIBS!) do (
    echo.
    echo [TRY] Установка %%P...
    python -m pip install %%P
    if errorlevel 1 (
        echo [WARNING] Не удалось скачать %%P — пропускаю...
        set "FAILED=!FAILED! %%P"
    ) else (
        echo [OK] %%P успешно установлена.
    )
)

echo.
echo ============================================================
if "!FAILED!"=="" (
    echo  Всё скачалось!
) else (
    echo  Не удалось скачать эти библиотеки:!FAILED!
)
echo ============================================================
echo.
pause
endlocal
exit /b 0
