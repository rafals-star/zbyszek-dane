@echo off
rem Zbyszek: pobiera swieze dane z GitHuba i zapisuje je do folderu addonu.
rem Po zakonczeniu wpisz w grze /reload.
cd /d "%~dp0"
echo Pobieram dane z GitHuba...
git pull --quiet
if errorlevel 1 echo UWAGA: git pull sie nie udal, buduje z danych, ktore sa na dysku.
py build_addon.py --out "D:\Diablo\World of Warcraft\_forever_\Interface\AddOns\Zbyszek\Dane.lua"
if errorlevel 1 echo BLAD: nie udalo sie zbudowac pliku Dane.lua.
echo.
echo Gotowe. W grze wpisz /reload.
pause
