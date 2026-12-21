@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "OMP_NUM_THREADS=4"
set "REPO_ROOT=%~dp0..\.."
set "DEMO_VENV=%~dp0.venv"
set "CONDA_PY=%USERPROFILE%\miniconda3\envs\qldapm\python.exe"

if defined KEYBOARD_OCR_MODEL_DIR goto choose_python
if exist "%REPO_ROOT%\ocr_models\english_g2.pth" (
    set "KEYBOARD_OCR_MODEL_DIR=%REPO_ROOT%\ocr_models"
) else if exist "%LOCALAPPDATA%\Temp\qldapm-model3-ocr\english_g2.pth" (
    set "KEYBOARD_OCR_MODEL_DIR=%LOCALAPPDATA%\Temp\qldapm-model3-ocr"
) else (
    set "KEYBOARD_OCR_MODEL_DIR=%LOCALAPPDATA%\QLDAPM\model3-ocr"
)

:choose_python
if defined MODEL3_DEMO_PYTHON goto run_demo
if exist "%CONDA_PY%" (
    set "MODEL3_DEMO_PYTHON=%CONDA_PY%"
    goto check_dependencies
)
if exist "%LOCALAPPDATA%\Temp\qldapm-model3-venv\Scripts\python.exe" (
    set "MODEL3_DEMO_PYTHON=%LOCALAPPDATA%\Temp\qldapm-model3-venv\Scripts\python.exe"
    goto run_demo
)
if exist "%DEMO_VENV%\Scripts\python.exe" goto use_demo_venv
where python >nul 2>&1
if errorlevel 1 (
    echo Khong tim thay Python. Cai Python 3.13 va bat Add Python to PATH.
    goto failed
)
python -m venv --system-site-packages "%DEMO_VENV%"
if errorlevel 1 goto failed

:use_demo_venv
set "MODEL3_DEMO_PYTHON=%DEMO_VENV%\Scripts\python.exe"

:check_dependencies
"%MODEL3_DEMO_PYTHON%" -c "import cv2, easyocr, numpy, PIL, scipy" >nul 2>&1
if not errorlevel 1 goto run_demo
echo Dang cai thu vien demo. Buoc nay chi can trong lan dau.
"%MODEL3_DEMO_PYTHON%" -m pip install -r "%REPO_ROOT%\image-processing\requirements-keyboard-model3.txt"
if errorlevel 1 goto failed

:run_demo
"%MODEL3_DEMO_PYTHON%" "%~dp0demo.py" --port 0 --download-ocr %*
if errorlevel 1 goto failed
exit /b 0

:failed
echo Demo chua khoi dong duoc. Xem thong bao phia tren.
pause
exit /b 1
