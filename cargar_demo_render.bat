@echo off
REM Carga (o borra con --borrar) los DATOS DE EJEMPLO en la base de Render, desde este computador.
REM Usa el mismo archivo con la URL que actualizar_render.bat: %%USERPROFILE%%\plazadata_render_url.txt
setlocal
set "ARCHIVO_URL=%USERPROFILE%\plazadata_render_url.txt"
if not exist "%ARCHIVO_URL%" (
  echo Falta el archivo %ARCHIVO_URL% con la External Database URL de Render.
  exit /b 1
)
set /p DATABASE_URL=<"%ARCHIVO_URL%"
set PYTHONUTF8=1
cd /d "%~dp0"
python cargar_demo.py %*
echo.
pause
endlocal
