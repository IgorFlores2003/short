#!/usr/bin/env python3
"""Front local do Gerador de Shorts. Abre no navegador: http://127.0.0.1:8765"""
import json
import mimetypes
import re
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

import requests

RAIZ = Path(__file__).parent
SAIDA = RAIZ / "saida"
DIST = RAIZ / "frontend" / "dist" / "frontend" / "browser"
PORTA = 8765
PY = sys.executable

job = {"rodando": False, "log": [], "titulo": "", "proc": None, "fim": 0, "ok": None,
       "progresso": {"etapa": -1, "pct": 0, "texto": ""}}
PESOS = [0.50, 0.05, 0.25, 0.20]   # transcrição, cenas, IA, renderização
_est = {}


def acompanhar(linha):
    """Lê as linhas do gerador e mantém etapa, porcentagem total e texto do momento."""
    e = _est
    def fixa(etapa, sub, texto):
        e["etapa"], e["sub"], e["texto"] = etapa, sub, texto
    if "Transcrevendo" in linha:
        fixa(0, 0.0, "Transcrevendo o áudio")
    elif "Transcrição em cache" in linha:
        fixa(0, 1.0, "Transcrição já pronta")
    elif re.fullmatch(r"\d+%", linha):
        fixa(0, int(linha[:-1]) / 100, f"Transcrevendo o áudio — {linha}")
    elif "Detectando cenas" in linha:
        fixa(1, 0.0, "Detectando cenas")
    elif "IA local procurando" in linha:
        fixa(2, 0.0, "IA procurando os melhores momentos")
    elif (m := re.match(r"janela (\d+)/(\d+)", linha)):
        fixa(2, 0.6 * int(m[1]) / int(m[2]), f"IA procurando momentos — janela {m[1]}/{m[2]}")
    elif "Juiz da IA" in linha:
        fixa(2, 0.6, "IA avaliando os finalistas")
    elif (m := re.match(r"avaliando (\d+)/(\d+)", linha)):
        fixa(2, 0.6 + 0.4 * int(m[1]) / int(m[2]), f"IA avaliando finalistas — {m[1]}/{m[2]}")
    elif (m := re.match(r"• Short (\d+)/(\d+)", linha)):
        e.update(etapa=3, atual=int(m[1]), total=int(m[2]), sub=0.0)
        e["texto"] = f"Renderizando Short {m[1]}/{m[2]} — 0%"
        e["render"] = True
    elif (m := re.match(r"render (\d+)%", linha)) and e.get("etapa") == 3:
        r = int(m[1]) / 100
        e["sub"] = (e["atual"] - 1 + r) / e["total"]
        e["texto"] = f"Renderizando Short {e['atual']}/{e['total']} — {m[1]}%"
    elif linha.startswith("Pronto"):
        e.update(etapa=4, sub=1.0, texto="Concluído")
    else:
        return False
    et = e["etapa"]
    if et >= 4:
        g = 1.0
    elif e.get("so_render") or (et == 3 and e.get("primeiro_render")):
        g = e["sub"]
    else:
        g = sum(PESOS[:et]) + PESOS[et] * e["sub"]
    job["progresso"] = {"etapa": min(et, 3) if et < 4 else 4, "pct": int(round(g * 100)), "texto": e["texto"]}
    return True
trava = threading.Lock()


def garantir_ollama():
    try:
        requests.get("http://localhost:11434/api/tags", timeout=2)
    except requests.RequestException:
        subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(3)


def iniciar_job(titulo, cmd):
    with trava:
        if job["rodando"]:
            return False
        job.update(rodando=True, log=[], titulo=titulo, fim=0, ok=None,
                   progresso={"etapa": -1, "pct": 0, "texto": "Iniciando"})
        _est.clear()
        _est["so_render"] = "refazer.py" in " ".join(map(str, cmd))

    def leitor():
        p = subprocess.Popen(cmd, cwd=RAIZ, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, bufsize=1)
        job["proc"] = p
        buf = ""
        while True:
            ch = p.stdout.read(1)
            if not ch:
                break
            if ch in "\r\n":
                l = buf.strip()
                if l and not acompanhar(l) or (l and not re.match(r"(render )?\d+%$|janela |avaliando ", l)):
                    job["log"].append(l)
                buf = ""
            else:
                buf += ch
        if buf.strip():
            acompanhar(buf.strip()) or job["log"].append(buf.strip())
        p.wait()
        job.update(rodando=False, fim=time.time(), ok=(p.returncode == 0), proc=None)
        if p.returncode == 0:
            job["progresso"] = {"etapa": 4, "pct": 100, "texto": "Concluído"}

    threading.Thread(target=leitor, daemon=True).start()
    return True


def projetos():
    out = []
    if SAIDA.exists():
        for d in sorted(SAIDA.iterdir(), key=lambda x: -x.stat().st_mtime):
            sel = d / "selecao.json"
            if not sel.exists():
                continue
            itens = json.loads(sel.read_text())
            shorts = []
            for i, c in enumerate(itens, 1):
                f = d / f"short_{i:02d}.mp4"
                t = d / f"short_{i:02d}.txt"
                shorts.append({"i": i, "texto": t.read_text() if t.exists() else "", "arquivo": f.name if f.exists() else None,
                               "v": int(f.stat().st_mtime) if f.exists() else 0, **c})
            out.append({"nome": d.name, "shorts": shorts})
    return out


def perfil():
    f = RAIZ / "perfil.json"
    return json.loads(f.read_text()) if f.exists() else {}


def escolher_video():
    s = 'POSIX path of (choose file with prompt "Escolha o vídeo" of type {"public.movie"})'
    r = subprocess.run(["osascript", "-e", s], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost"):
            return self._json({"erro": "host"}, 403)
        if not self.path.startswith(("/api/", "/media/")):
            return self.estatico(unquote(self.path.split("?")[0]))
        if self.path == "/api/estado":
            self._json({"job": {"rodando": job["rodando"], "titulo": job["titulo"],
                                "log": job["log"][-200:], "ok": job["ok"],
                                "progresso": job["progresso"]},
                        "projetos": projetos(), "perfil": perfil()})
        elif self.path.startswith("/media/"):
            self.media(unquote(self.path[7:].split("?")[0]))
        else:
            self._json({"erro": "não encontrado"}, 404)

    def estatico(self, caminho):
        """Serve o front Angular compilado (frontend/dist/frontend/browser)."""
        if not DIST.exists():
            b = "Front não compilado. Rode: cd frontend && npm install && npm run build".encode()
            self.send_response(503)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            return self.wfile.write(b)
        f = (DIST / caminho.lstrip("/")).resolve()
        if caminho in ("", "/") or not f.is_file() or DIST.resolve() not in f.parents:
            f = DIST / "index.html"
        b = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(f.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(b)

    def media(self, rel):
        f = (SAIDA / rel).resolve()
        if SAIDA.resolve() not in f.parents or not f.is_file():
            return self._json({"erro": "não encontrado"}, 404)
        tam = f.stat().st_size
        ini, fim = 0, tam - 1
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        code = 200
        if m and (m.group(1) or m.group(2)):
            code = 206
            if m.group(1):
                ini = int(m.group(1))
                fim = int(m.group(2)) if m.group(2) else fim
            else:
                ini = max(0, tam - int(m.group(2)))
        fim = min(fim, tam - 1)
        self.send_response(code)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(fim - ini + 1))
        if code == 206:
            self.send_header("Content-Range", f"bytes {ini}-{fim}/{tam}")
        self.end_headers()
        try:
            with f.open("rb") as fh:
                fh.seek(ini)
                resta = fim - ini + 1
                while resta > 0:
                    d = fh.read(min(1 << 20, resta))
                    if not d:
                        break
                    self.wfile.write(d)
                    resta -= len(d)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        # exige JSON (dispara preflight em sites externos) e host local
        if (self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost")
                or "application/json" not in self.headers.get("Content-Type", "")):
            return self._json({"erro": "proibido"}, 403)
        n = int(self.headers.get("Content-Length", 0))
        d = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/api/escolher":
            return self._json({"video": escolher_video()})
        if self.path == "/api/gerar":
            v = Path(d.get("video", "")).expanduser()
            if not v.is_file():
                return self._json({"erro": "Vídeo não encontrado."}, 400)
            garantir_ollama()
            cmd = [PY, "-u", "gerador.py", str(v), "--sem-abrir",
                   "--qtd", str(int(d.get("qtd", 5))), "--min", str(int(d.get("min", 20))),
                   "--max", str(int(d.get("max", 55))),
                   "--modelo-whisper", d.get("modelo", "small"),
                   "--modo", "preencher" if d.get("modo") == "preencher" else "fundo",
                   "--nomes", str(d.get("nomes", "")),
                   "--musica", "nenhuma" if d.get("musica") == "nenhuma" else "auto"]
            ok = iniciar_job(f"Gerando Shorts de {v.name}", cmd)
            return self._json({"ok": ok})
        if self.path == "/api/salvar":
            pasta = (SAIDA / d["pasta"]).resolve()
            if SAIDA.resolve() not in pasta.parents:
                return self._json({"erro": "pasta"}, 400)
            sel = pasta / "selecao.json"
            itens = json.loads(sel.read_text())
            for e in d["itens"]:
                c = itens[int(e["i"]) - 1]
                c["comentario"] = str(e["comentario"]).strip()[:120]
                c.pop("emoji", None)
            sel.write_text(json.dumps(itens, ensure_ascii=False, indent=2))
            return self._json({"ok": True})
        if self.path == "/api/renderizar":
            pasta = (SAIDA / d["pasta"]).resolve()
            if SAIDA.resolve() not in pasta.parents:
                return self._json({"erro": "pasta"}, 400)
            qs = ",".join(str(int(x)) for x in d.get("indices", []))
            ok = iniciar_job("Renderizando de novo", [PY, "-u", "refazer.py", str(pasta), qs])
            return self._json({"ok": ok})
        if self.path == "/api/parar":
            if job["proc"]:
                job["proc"].terminate()
            return self._json({"ok": True})
        if self.path == "/api/abrir":
            pasta = (SAIDA / d["pasta"]).resolve()
            if SAIDA.resolve() in pasta.parents:
                subprocess.run(["open", str(pasta)])
            return self._json({"ok": True})
        self._json({"erro": "não encontrado"}, 404)


if __name__ == "__main__":
    SAIDA.mkdir(exist_ok=True)
    srv = ThreadingHTTPServer(("127.0.0.1", PORTA), H)
    url = f"http://127.0.0.1:{PORTA}"
    print(f"Gerador de Shorts rodando em {url}  (Ctrl+C para sair)")
    if "--sem-navegador" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
