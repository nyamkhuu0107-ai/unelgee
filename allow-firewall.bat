@echo off
net session >nul 2>&1
if not errorlevel 1 goto admin
if "%~1"=="elevated" goto failed
powershell -NoProfile -Command "try { Start-Process -FilePath '%~f0' -ArgumentList 'elevated' -Verb RunAs -ErrorAction Stop } catch { exit 1 }"
if errorlevel 1 goto failed
exit /b

:admin
netsh advfirewall firewall delete rule name="Unelgee 8080" >nul
netsh advfirewall firewall add rule name="Unelgee 8080" dir=in action=allow protocol=TCP localport=8080 remoteip=localsubnet profile=private
if errorlevel 1 goto failed
echo.
echo SUCCESS - port 8080 is open for this local network.
pause
exit /b

:failed
echo.
echo FAILED - the rule was NOT added. Run again and press Yes.
pause
exit /b 1