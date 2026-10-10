$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$mlRoot = if ($env:VYOMIX_ML_ROOT) {
    $env:VYOMIX_ML_ROOT
} else {
    Join-Path (Split-Path -Parent $root) 'VYOMIX_ML'
}
$pythonRoot = if ($env:VYOMIX_PYTHON_ROOT) {
    $env:VYOMIX_PYTHON_ROOT
} else {
    Join-Path $env:LOCALAPPDATA 'VYOMIX\python\.venv'
}
$env:VYOMIX_PYTHON_ROOT = $pythonRoot
$python = Join-Path $pythonRoot 'Scripts\python.exe'
$app = Join-Path $root 'dist\win-unpacked\VYOMIX.exe'

if (-not (Test-Path (Join-Path $mlRoot 'api.py'))) {
    throw "Trained ML workspace not found at '$mlRoot'. Set VYOMIX_ML_ROOT to its location."
}

if (-not (Test-Path $python)) {
    Write-Host 'Creating missing Python virtual environment...'
    & py -3.12 -m venv $pythonRoot
    if (-not (Test-Path $python)) {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show('Python virtual environment could not be created. Please install Python 3.12+ and try again.', 'VYOMIX Startup Error')
        exit 1
    }
}

& $python -m pip install -r (Join-Path $root 'requirements.txt')
if ($LASTEXITCODE -ne 0) {
    throw 'VYOMIX Python dependencies could not be installed.'
}

if (-not (Test-Path $app)) {
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show('VYOMIX is not installed correctly. Please rebuild the desktop app.', 'VYOMIX')
    exit 1
}

$env:VYOMIX_ML_ROOT = $mlRoot

$auth = Start-Process -FilePath $python -ArgumentList '-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1', '--port', '8000' -WorkingDirectory $root -WindowStyle Hidden -PassThru
$models = Start-Process -FilePath $python -ArgumentList '-m', 'uvicorn', 'api:app', '--app-dir', $mlRoot, '--host', '127.0.0.1', '--port', '8001' -WorkingDirectory $mlRoot -WindowStyle Hidden -PassThru
$screening = Start-Process -FilePath $python -ArgumentList '-m', 'uvicorn', 'backend.api.main:app', '--host', '127.0.0.1', '--port', '8003' -WorkingDirectory $root -WindowStyle Hidden -PassThru

try {
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try {
            $authResponse = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8000/' -TimeoutSec 1
            $modelsResponse = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8001/' -TimeoutSec 1
            $screeningResponse = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8003/' -TimeoutSec 1
            if ($authResponse.StatusCode -eq 200 -and $modelsResponse.StatusCode -eq 200 -and $screeningResponse.StatusCode -eq 200) {
                $ready = $true
                break
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }

    if (-not $ready) {
        throw 'The VYOMIX services did not start.'
    }

    $desktopApp = Start-Process -FilePath $app -WorkingDirectory (Split-Path $app) -PassThru
    Wait-Process -Id $desktopApp.Id
} catch {
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show($_.Exception.Message, 'VYOMIX Startup Error')
} finally {
    Stop-Process -Id $auth.Id -Force -ErrorAction SilentlyContinue
    Stop-Process -Id $models.Id -Force -ErrorAction SilentlyContinue
    Stop-Process -Id $screening.Id -Force -ErrorAction SilentlyContinue
}