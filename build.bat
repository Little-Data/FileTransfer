@echo off
cd /d "%~dp0"
set BUILD_RC=1
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --noconsole ^
    --icon "%cd%\filetransfer\ico\file-transfer_256x256.ico" ^
    --add-data "%cd%\filetransfer\ico\file-transfer_256x256.ico;filetransfer/ico" ^
    --name FileTransfer --distpath dist --workpath build ^
    app.py
if errorlevel 1 (
    echo Build FAILED: PyInstaller error, or dist\FileTransfer.exe is in use - close it and retry.
    goto :done
)
if exist "dist\FileTransfer.exe" (
    echo Build OK: dist\FileTransfer.exe
    set BUILD_RC=0
) else (
    echo Build FAILED
)
:done
echo.
pause
exit /b %BUILD_RC%
