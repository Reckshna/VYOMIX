# VYOMIX Desktop App

## 1) Install Node.js
Download and install Node.js from https://nodejs.org/

## 2) Install project dependencies
Open PowerShell in this folder and run:

```powershell
npm install
```

## 3) Create the Python environment
All three backend services, including the trained-model API in the sibling `VYOMIX_ML` workspace, use one app-managed environment outside OneDrive. Python 3.12 is preferred because it loads the native pandas dependencies required by both prediction modules on the current Windows setup. Do not create or use a separate `VYOMIX_ML\.venv` for the desktop launch.

```powershell
$pythonRoot = Join-Path $env:LOCALAPPDATA 'VYOMIX\python\.venv'
py -3.12 -m venv $pythonRoot
$python = Join-Path $pythonRoot 'Scripts\python.exe'
& $python -m pip install --upgrade pip
& $python -m pip install -r requirements.txt
```

`npm start` runs the environment preflight automatically and provisions this environment if it is missing.

## 4) Run the desktop app during development
```powershell
npm start
```

The development launcher requires the backend virtual environment and the sibling `VYOMIX_ML` workspace. For normal use, install the Windows installer from the `dist` folder and configure `VYOMIX_ML_ROOT` to the trained ML workspace if it is not beside the app.

## 5) Build the Windows installer
```powershell
npx electron-builder
```

This creates an installer in the `dist` folder.

## 6) Backend services during development
The desktop launcher starts the auth API, trained-model API, and screening API. When running from source, start them with:

```powershell
$python = Join-Path $env:LOCALAPPDATA 'VYOMIX\python\.venv\Scripts\python.exe'
& $python -m uvicorn backend.main:app --reload --port 8000
& $python -m uvicorn api:app --app-dir ..\VYOMIX_ML --host 127.0.0.1 --port 8001
& $python -m uvicorn backend.api.main:app --reload --port 8003
```

Set `VYOMIX_ML_ROOT` if the sibling `VYOMIX_ML` folder is stored elsewhere.
