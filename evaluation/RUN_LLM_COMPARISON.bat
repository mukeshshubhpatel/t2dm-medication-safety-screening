@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0.."
set MODELS=
findstr /B "OPENAI_API_KEY=" .env >nul && set MODELS=!MODELS! openai:gpt-4o-mini
echo Checking Ollama...
ollama list > evaluation\results\llm_comparison\ollama_models.txt 2>&1
if errorlevel 1 (echo Ollama is not running. Start the Ollama app, then run this again. & pause & exit /b 1)
set HAS_SLM=0
for %%M in (qwen2.5:3b llama3.2:3b phi3:mini gemma2:2b llama3.1:8b mistral:7b qwen2.5:7b) do (
  findstr /B /C:"%%M " evaluation\results\llm_comparison\ollama_models.txt >nul && (set MODELS=!MODELS! ollama:%%M& set HAS_SLM=1)
)
if "!HAS_SLM!"=="0" (echo No small model found in Ollama - downloading qwen2.5:3b... & ollama pull qwen2.5:3b && set MODELS=!MODELS! ollama:qwen2.5:3b)
echo.
echo Models to compare:!MODELS!
echo 22 cases x 3 arms x 3 runs per model. Local models can take 20-40 minutes each.
echo Answers are saved as they arrive; if it stops, run this file again to continue.
python -c "import openai, requests, dotenv" 2>nul || python -m pip install --quiet openai requests python-dotenv
python evaluation\compare_llms.py --models!MODELS!
echo.
echo Done. Results: evaluation\results\llm_comparison\summary.csv
pause
