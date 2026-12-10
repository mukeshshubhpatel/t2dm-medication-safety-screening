@echo off
cd /d "%~dp0"
if not exist logs mkdir logs
echo Checking Python packages...
python -c "import streamlit, pandas, openpyxl, plotly, dotenv, requests" 2>nul || (echo Installing missing packages, this can take a few minutes... & python -m pip install -r requirements.txt)
python -c "import streamlit, pandas, openpyxl, plotly, dotenv, requests" > logs\startup_check.txt 2>&1 || (echo. & echo Package install failed. See logs\startup_check.txt & pause & exit /b 1)
echo Starting the apps. THREE MINIMISED WINDOWS WILL RUN THE APPS - DO NOT CLOSE THEM.
start "KEEP OPEN - Patient portal 8503" /min cmd /k "python -m streamlit run Patient_portal_Sept26.py --server.port 8503 --server.headless true > logs\patient_portal.log 2>&1"
start "KEEP OPEN - Clinical portal 8504" /min cmd /k "python -m streamlit run Clinical_portal_Sept26.py --server.port 8504 --server.headless true > logs\clinical_portal.log 2>&1"
start "KEEP OPEN - Symptom check-in 8505" /min cmd /k "python -m streamlit run Patient_survey_Sept26.py --server.port 8505 --server.headless true > logs\checkin.log 2>&1"
echo Waiting for the apps to start...
timeout /t 12 /nobreak >nul
start "" http://localhost:8504
start "" http://localhost:8505
echo.
echo Opened the Clinical portal (8504) and Symptom check-in (8505) in your browser.
echo Patient portal: http://localhost:8503
echo To stop the apps later, close the three "KEEP OPEN" windows on the taskbar.
pause
