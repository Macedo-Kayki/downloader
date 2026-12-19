@echo off
cd /d "%~dp0"
if not exist .venv (
  echo Criando ambiente virtual...
  python -m venv .venv
  .venv\Scripts\python -m pip install -r requirements.txt
)
.venv\Scripts\python -c "import playwright, requests" 2>nul || .venv\Scripts\python -m pip install -r requirements.txt
rem Atualiza o yt-dlp (as plataformas mudam com frequencia)
.venv\Scripts\python -m pip install -q -U "yt-dlp[default]"
start "" http://127.0.0.1:8765
.venv\Scripts\python app.py
