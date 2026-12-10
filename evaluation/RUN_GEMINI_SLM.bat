@echo off
cd /d "%~dp0.."
echo === Gemini Flash (LLM) + Llama 3.2 3B (SLM) comparison ===
findstr /B "GEMINI_API_KEY=" .env >nul || (echo GEMINI_API_KEY missing in .env & pause & exit /b 1)
ollama list >nul 2>&1 || (echo Ollama is not running. Start the Ollama app, then run this again. & pause & exit /b 1)
echo Downloading llama3.2:3b if needed (about 2 GB, first time only)...
ollama pull llama3.2:3b
python -c "import openai, requests, dotenv" 2>nul || python -m pip install --quiet openai requests python-dotenv
echo Running: 22 cases x 3 arms x 3 runs per model. Answers are saved as they arrive.
python evaluation\compare_llms.py --models gemini:gemini-flash-latest ollama:llama3.2:3b
echo.
python evaluation\precision_recall.py > nul
echo Done. Results: evaluation\results\llm_comparison\summary.csv and precision_recall.csv
echo If some calls failed (e.g. free-tier limits), run this file again later to retry only those.
pause
