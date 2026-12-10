@echo off
cd /d "%~dp0"
echo === Unit tests ===
python -m unittest discover -s tests
echo.
echo === 22-case evaluation (before vs after fixes) ===
python evaluation\run_before_after.py
echo.
echo === Algorithm 1 evaluation ===
python evaluation\evaluate_algorithm1.py > evaluation\results\algorithm1\console.txt && echo Saved to evaluation\results\algorithm1\
pause
