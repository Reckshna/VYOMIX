@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating Python virtual environment for VYOMIX...
    py -3 -m venv .venv
    if errorlevel 1 (
        echo Failed to create .venv. Please install Python 3.12+ and ensure the "py" command is available.
        pause
        exit /b 1
    )
)

echo Starting VYOMIX services...
call ".venv\Scripts\activate.bat"

start "VYOMIX AUTH" cmd /k "python -m uvicorn backend.main:app --reload --port 8000"
start "VYOMIX TRAINED MODELS" /D "%~dp0..\VYOMIX_ML" cmd /k "python -m uvicorn api:app --app-dir . --host 127.0.0.1 --port 8001"
start "VYOMIX SCREENING API" cmd /k "python -m uvicorn backend.api.main:app --reload --port 8003"

timeout /t 5 /nobreak >nul
start "" "%~dp0index.html"

echo.
echo VYOMIX app launched.
echo Auth API: http://127.0.0.1:8000/docs
echo Trained model API: http://127.0.0.1:8001/docs
echo Screening API: http://127.0.0.1:8003/docs
echo Frontend file: %~dp0index.html
pause
