@echo off
cd /d "%~dp0.."
echo === LLM: gpt-oss:120b-cloud (Ollama Cloud)   SLMs: llama3.2:3b, gemma3:4b (local) ===
ollama list >nul 2>&1 || (echo Ollama is not running. Start the Ollama app, then run this again. & pause & exit /b 1)
echo.
echo Step 1: sign in to Ollama (needed for cloud models). If a browser link appears, open it and approve.
ollama signin
echo.
echo Step 2: getting models (gemma3:4b is about 3 GB the first time)...
ollama pull gpt-oss:120b-cloud
ollama pull llama3.2:3b
ollama pull gemma3:4b
python -c "import openai, requests, dotenv" 2>nul || python -m pip install --quiet openai requests python-dotenv
echo.
echo Step 3: running 22 cases x 3 arms x 3 runs per model. Answers are saved as they arrive.
python evaluation\compare_llms.py --models ollama:gpt-oss:120b-cloud ollama:llama3.2:3b ollama:gemma3:4b
python evaluation\precision_recall.py > nul
echo.
echo Done. Results: evaluation\results\llm_comparison\summary.csv and precision_recall.csv
echo If a model was paused (free-tier limit), run this file again later: it continues where it stopped.
pause
