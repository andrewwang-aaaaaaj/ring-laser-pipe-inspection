@echo off
setlocal
cd /d "%~dp0"

echo [1/2] Cleaning old build...
taskkill /f /im "3D scaner.exe" >nul 2>&1
if exist build rmdir /s /q build
if exist "dist\3D scaner" rmdir /s /q "dist\3D scaner"

echo [2/2] Building 3D scaner.exe...
".venv-open3d\Scripts\python.exe" -m PyInstaller ^
  --noconfirm --clean --console ^
  --name "3D scaner" ^
  --icon "assets\icon.ico" ^
  --add-data "assets;assets" ^
  --add-data "outputs_engineering\inspection\ui_data.json;outputs_engineering\inspection" ^
  --add-data "outputs_engineering\inspection\metrics.json;outputs_engineering\inspection" ^
  --add-data "outputs_engineering\benchmark50;outputs_engineering\benchmark50" ^
  --add-data "outputs_engineering\dataset\camera\images;outputs_engineering\dataset\camera\images" ^
  --exclude-module open3d ^
  --exclude-module scipy ^
  --exclude-module matplotlib ^
  "3d_scaner.py"

if errorlevel 1 (
  echo BUILD FAILED
  exit /b 1
)

copy /y "packaging\3D scaner.bat" "dist\3D scaner\3D scaner.bat" >nul
copy /y "packaging\README_3D_scaner.txt" "dist\3D scaner\README_3D_scaner.txt" >nul

echo.
echo Done: dist\3D scaner\3D scaner.bat
