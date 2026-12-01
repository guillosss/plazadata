@echo off
REM Actualiza la base de PlazaData en Render con los precios del DANE, desde este computador (Colombia).
REM La URL de la base (con su contraseña) se lee de un archivo FUERA del proyecto, para que nunca llegue a GitHub:
REM   %USERPROFILE%\plazadata_render_url.txt   (una sola línea: la External Database URL de plazadata-db)
setlocal
set "ARCHIVO_URL=%USERPROFILE%\plazadata_render_url.txt"
if not exist "%ARCHIVO_URL%" (
  echo Falta el archivo %ARCHIVO_URL% con la External Database URL de Render.
  exit /b 1
)
set /p DATABASE_URL=<"%ARCHIVO_URL%"
REM Python en UTF-8: evita errores al escribir tildes y símbolos en el log de Windows
set PYTHONUTF8=1
cd /d "%~dp0"
echo ==== %date% %time% >> "%USERPROFILE%\plazadata_actualizacion.log"
python actualizar_sipsa.py >> "%USERPROFILE%\plazadata_actualizacion.log" 2>&1
set RESULTADO=%errorlevel%
echo Resultado: %RESULTADO% >> "%USERPROFILE%\plazadata_actualizacion.log"
REM Después de actualizar, reentrena los modelos de IA (pronóstico y variaciones inusuales). Si falla, los precios ya quedaron.
if "%RESULTADO%"=="0" (
  python entrenar_modelos.py >> "%USERPROFILE%\plazadata_actualizacion.log" 2>&1
  echo Modelos de IA: %errorlevel% >> "%USERPROFILE%\plazadata_actualizacion.log"
)
endlocal & exit /b %RESULTADO%
