@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist "reports\desktop" mkdir "reports\desktop"
set "SG_LOG=%CD%\reports\desktop\start_all.log"
set "SG_PY="
set "SG_ARGS="
echo [%DATE% %TIME%] Start requested >> "%SG_LOG%"
if exist ".venv\Scripts\python.exe" call :probeStable ".venv\Scripts\python.exe" ""
if defined SG_PY goto run
if exist ".venv-py313\Scripts\python.exe" call :probeStable ".venv-py313\Scripts\python.exe" ""
if defined SG_PY goto run
if exist ".venv-py314\Scripts\python.exe" call :probeStable ".venv-py314\Scripts\python.exe" ""
if defined SG_PY goto run
if exist ".venv-py315\Scripts\python.exe" call :probeStable ".venv-py315\Scripts\python.exe" ""
if defined SG_PY goto run
call :probeStable "py.exe" "-3.13"
if defined SG_PY goto run
call :probeStable "py.exe" "-3.14"
if defined SG_PY goto run
call :probeStable "py.exe" "-3.15"
if defined SG_PY goto run
call :probeStable "python3.13.exe" ""
if defined SG_PY goto run
call :probeStable "python3.14.exe" ""
if defined SG_PY goto run
call :probeStable "python3.15.exe" ""
if defined SG_PY goto run
for %%V in (3.13 3.14 3.15) do (
  call :probeStable "%LOCALAPPDATA%\Python\pythoncore-%%V-64\python.exe" ""
  call :probeStable "%LOCALAPPDATA%\Python\pythoncore-%%V\python.exe" ""
  call :probeStable "%LOCALAPPDATA%\Python\bin\python%%V.exe" ""
)
if defined SG_PY goto run
for %%V in (313 314 315) do (
  call :probeStable "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" ""
  call :probeStable "%ProgramFiles%\Python%%V\python.exe" ""
)
if defined SG_PY goto run
call :probeStable "python.exe" ""
if defined SG_PY goto run
call :probeStable "python3.exe" ""
if defined SG_PY goto run
call :probeStable "%LOCALAPPDATA%\Python\bin\python.exe" ""
if defined SG_PY goto run

echo KHONG TIM THAY PYTHON 3.13, 3.14 HOAC 3.15.
echo Hay cai Python 3.13, 3.14 hoac 3.15 tu python.org/downloads/windows/.
echo Chi can cai mot phien ban; khong can go Python hien tai.
echo [%DATE% %TIME%] ERROR: No supported Python found >> "%SG_LOG%"
pause
exit /b 1
:run
if /I "%~1"=="--replace-admin" goto replaceAdmin
if /I "%~1"=="--admin-recovery" goto adminRecovery
if exist "data\RESET_ADMIN_ONCE" (
  "%SG_PY%" %SG_ARGS% "admin_recovery.py" --reset-once
  if errorlevel 1 (
    pause
    exit /b 1
  )
)
echo Dang khoi dong voi Python: %SG_PY% %SG_ARGS%
echo [%DATE% %TIME%] Runtime: %SG_PY% %SG_ARGS% >> "%SG_LOG%"
"%SG_PY%" %SG_ARGS% -c "import os,sys,getpass; from storage import init_db,connect,seed_demo,has_admin; init_db(); db=connect(); ready=has_admin(db); count=db.execute('SELECT COUNT(*) FROM products').fetchone()[0]; db.close(); sys.exit(0) if not ready or count else None; pw=os.environ.get('STREAMGUARD_DEMO_SELLER_PASSWORD'); supplied=bool(pw); pw=pw or getpass.getpass('Demo Seller password (10+ characters): '); confirm=pw if supplied else getpass.getpass('Confirm password: '); sys.exit('Passwords do not match or are too short.') if pw!=confirm or len(pw)<10 else None; seed_demo(password=pw); db=connect(); count=db.execute('SELECT COUNT(*) FROM products').fetchone()[0]; db.close(); sys.exit(0 if count else 1)"
if errorlevel 1 (
  echo Khong the khoi tao san pham mau. Kiem tra mat khau hoac SQLite.
  echo [%DATE% %TIME%] ERROR: Demo product initialization failed >> "%SG_LOG%"
  pause
  exit /b 1
)
"%SG_PY%" %SG_ARGS% "start_all.py" >> "%SG_LOG%" 2>&1
set "SG_CODE=%ERRORLEVEL%"
if not "%SG_CODE%"=="0" (
  echo.
  echo Khong the mo StreamGuard. Xem reports\desktop\start_all.log.
  echo [%DATE% %TIME%] ERROR: startup exit %SG_CODE% >> "%SG_LOG%"
  pause
  exit /b %SG_CODE%
)
exit /b 0
:replaceAdmin
"%SG_PY%" %SG_ARGS% "admin_recovery.py" --replace
set "SG_CODE=%ERRORLEVEL%"
pause
exit /b %SG_CODE%
:adminRecovery
"%SG_PY%" %SG_ARGS% "admin_recovery.py"
set "SG_CODE=%ERRORLEVEL%"
pause
exit /b %SG_CODE%
:probeStable
set "SG_TEST=%~1"
set "SG_TEST_ARGS=%~2"
"%SG_TEST%" %SG_TEST_ARGS% -c "import sys;sys.exit(0 if sys.version_info[:2] in ((3,13),(3,14),(3,15)) else 1)" >nul 2>&1
if not errorlevel 1 (
  if not defined SG_PY (
    set "SG_PY=%SG_TEST%"
    set "SG_ARGS=%SG_TEST_ARGS%"
  )
)
exit /b 0
