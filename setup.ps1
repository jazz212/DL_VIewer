# PowerShell script to set up a virtual environment and install dependencies
# Usage: .\setup.ps1

# Ensure Python is available
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) {
    Write-Host "Python is not installed or not in PATH. Please install Python 3.9+ from https://www.python.org/downloads/ and ensure \"Add Python to PATH\" is selected."
    exit 1
}

# Create virtual environment in .venv folder
$venvPath = Join-Path $PSScriptRoot '.venv'
if (-not (Test-Path $venvPath)) {
    python -m venv $venvPath
    Write-Host "Created virtual environment at $venvPath"
} else {
    Write-Host "Virtual environment already exists at $venvPath"
}

# Activate virtual environment
$activateScript = Join-Path $venvPath 'Scripts\activate.ps1'
if (Test-Path $activateScript) {
    & $activateScript
    Write-Host "Virtual environment activated."
} else {
    Write-Host "Activation script not found."
    exit 1
}

# Upgrade pip and install requirements
python -m pip install --upgrade pip
python -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')

Write-Host "All dependencies installed. You can now run the app via .\\run.bat (which will use the system Python) or activate the venv and run python main.py."
