@echo off
REM Entrena los modelos de IA de PlazaData (pronóstico y variaciones inusuales) sobre la base de Render, desde este computador.
REM La URL de la base se lee de %USERPROFILE%\plazadata_render_url.txt (fuera del proyecto, nunca llega a GitHub).
REM La primera vez instala las librerías:  python -m pip install -r requirements-modelos.txt
setlocal
set "ARCHIVO_URL=%USERPROFILE%\plazadata_render_url.txt"
if not exist "%ARCHIVO_URL%" (
  echo Falta el archivo %ARCHIVO_URL% con la External Database URL de Render.
  pause
  exit /b 1
)
set /p DATABASE_URL=<"%ARCHIVO_URL%"
set PYTHONUTF8=1
cd /d "%~dp0"
python entrenar_modelos.py
pause
endlocal
