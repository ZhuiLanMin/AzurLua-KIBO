@echo off
rem Template for the shipped launcher. Keep this file pure ASCII:
rem Windows parses .cmd as GBK, and a UTF-8 Chinese string here would break
rem the parser (we hit that once already with the release launcher).
rem
rem Deploy: copy tools\start-map.cmd next to kibo-server.exe,
rem then rename it to the localized launcher name used in the zip.
cd /d "%~dp0"
echo Starting map server...
start "" kibo-server.exe --no-browser
timeout /t 3 /nobreak >nul
start "" http://127.0.0.1:8770/map.html
echo.
echo Server running at http://127.0.0.1:8770
echo Close the kibo-server window to stop the service.
timeout /t 6 /nobreak >nul
exit /b 0
