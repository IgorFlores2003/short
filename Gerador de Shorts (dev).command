#!/bin/bash
# Duplo clique: sobe o servidor Python + o Angular (com recarga automática) de uma vez.
cd "$(dirname "$0")" || exit 1
[ -s "$HOME/.nvm/nvm.sh" ] && source "$HOME/.nvm/nvm.sh" >/dev/null 2>&1
command -v npm >/dev/null || { echo "Node/npm não encontrado."; read -r; exit 1; }
source venv/bin/activate
curl -s -m 2 http://localhost:11434/api/tags >/dev/null || { (ollama serve >/dev/null 2>&1 &); sleep 3; }
[ -d frontend/node_modules ] || (cd frontend && npm install)

python servidor.py --sem-navegador & PY=$!
trap 'kill $PY 2>/dev/null; exit' INT TERM EXIT
cd frontend && npm start -- --open
