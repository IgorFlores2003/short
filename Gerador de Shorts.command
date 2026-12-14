#!/bin/bash
# Duplo clique para abrir o Gerador de Shorts no navegador.
cd "$(dirname "$0")" || exit 1
source venv/bin/activate
# garante o Ollama rodando
curl -s -m 2 http://localhost:11434/api/tags >/dev/null || { (ollama serve >/dev/null 2>&1 &); sleep 3; }
# se já estiver aberto, só abre o navegador
if curl -s -m 1 http://127.0.0.1:8765/api/estado >/dev/null; then open http://127.0.0.1:8765; exit 0; fi
exec python servidor.py
