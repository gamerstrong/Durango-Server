@echo off
cd /d "%~dp0" || exit /b 1
"bin\Debug\net10.0\DurangoServer.exe" --game-port 8291 --gateway-port 8290 --saves saves-local-client --client-mod-allowlist "data\client-mod-allowlist.json" >> "realtest-returning-point3.log" 2>&1
