@echo off
:: CAUFASYSTEM backup scheduler on/off switch
:: On = 1 -> backups ON  (midnight DB backup + weekly media/config run)
:: On = 0 -> backups OFF (scheduler disabled, no nightly backup)
set On=0

python "%~dp0toggle_backup.py" %On%
pause
