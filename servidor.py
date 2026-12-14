#!/usr/bin/env python3
"""Front local do Gerador de Shorts. Abre no navegador: http://127.0.0.1:8765"""
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import requests

RAIZ = Path(__file__).parent
SAIDA = RAIZ / "saida"
DIST = RAIZ / "frontend" / "dist" / "frontend" / "browser"
PORTA = int(os.environ.get("PORTA", 8765))
PY = sys.executable

job = {"rodando": False, "log": [], "titulo": "", "proc": None, "fim": 0, "ok": None,
       "progresso": {"etapa": -1, "pct": 0, "texto": "", "restante": None, "decorrido": 0}}
trava = threading.Lock()

# Estimativa de tempo: segundos de processamento por segundo de vídeo em cada etapa
# (transcrição, cenas, IA) e por Short na renderização. Aprende com cada execução (tempos.json).
TEMPOS = RAIZ / "tempos.json"
PRIOR = {"0": 0.07, "1": 0.08, "2": 0.06, "render": 15.0}
_est = {}


def _novo_est(so_render, qtd):
    r = dict(PRIOR)
    try:
        r.update(json.loads(TEMPOS.read_text()))
    except (OSError, ValueError):
        pass
    agora = time.time()
    return {"ratios": r, "dur": 0.0, "qtd": qtd, "skip": {0, 1, 2} if so_render else set(),
            "etapa": -1, "t0": agora, "t_etapa": agora, "feitos": {}, "sub": 0.0,
            "texto": "Iniciando", "total": 0, "atual": 0, "pct_max": 0}


def _etapa(n):
    e, agora = _est, time.time()
    if n == e["etapa"]:
        return
    if e["etapa"] >= 0:
        e["feitos"][e["etapa"]] = agora - e["t_etapa"]
    e["etapa"], e["t_etapa"], e["sub"] = n, agora, 0.0


def acompanhar(linha):
    """Lê uma linha do gerador. Devolve True se for só progresso (não vai para o registro)."""
    e = _est
    if not e:
        return False

    def fixa(etapa, sub, texto, silencioso=True):
        _etapa(etapa)
        e["sub"], e["texto"] = sub, texto
        return silencioso

    if (m := re.match(r"Vídeo: .*\((\d+):(\d+)\)", linha)):
        e["dur"] = int(m[1]) * 60 + int(m[2])
        return False
    if "Transcrição em cache" in linha:
        e["skip"].add(0)
        return fixa(0, 1.0, "Transcrição já pronta", False)
    if "Transcrevendo com" in linha:
        return fixa(0, 0.0, "Transcrevendo o áudio", False)
    if re.fullmatch(r"\d+%", linha):
        return fixa(0, int(linha[:-1]) / 100, f"Transcrevendo o áudio — {linha}")
    if "Cenas em cache" in linha:
        e["skip"].add(1)
        return fixa(1, 1.0, "Cenas já detectadas", False)
    if "Detectando cenas" in linha:
        return fixa(1, 0.0, "Detectando cenas", False)
    if (m := re.match(r"cenas (\d+)%", linha)):
        return fixa(1, int(m[1]) / 100, f"Detectando cenas — {m[1]}%")
    if "IA local procurando" in linha:
        return fixa(2, 0.0, "IA procurando os melhores momentos", False)
    if (m := re.match(r"janela (\d+)/(\d+)", linha)):
        return fixa(2, 0.6 * int(m[1]) / int(m[2]), f"IA procurando momentos — janela {m[1]}/{m[2]}")
    if "Juiz da IA" in linha:
        return fixa(2, 0.6, "IA avaliando os finalistas", False)
    if (m := re.match(r"avaliando (\d+)/(\d+)", linha)):
        return fixa(2, 0.6 + 0.4 * int(m[1]) / int(m[2]), f"IA avaliando finalistas — {m[1]}/{m[2]}")
    if (m := re.match(r"• Short (\d+)/(\d+)", linha)):
        _etapa(3)
        e.update(atual=int(m[1]), total=int(m[2]), qtd=int(m[2]))
        e["sub"] = (e["atual"] - 1) / e["total"]
        e["texto"] = f"Renderizando Short {m[1]}/{m[2]} — 0%"
        return False
    if (m := re.match(r"render (\d+)%", linha)) and e["etapa"] == 3 and e["total"]:
        e["sub"] = (e["atual"] - 1 + int(m[1]) / 100) / e["total"]
        e["texto"] = f"Renderizando Short {e['atual']}/{e['total']} — {m[1]}%"
        return True
    return False


def progresso_atual():
    """Etapa, % total (baseada em tempo), texto e tempo restante estimado."""
    e = _est
    if not job["rodando"] or not e:
        return job["progresso"]
    agora = time.time()
    decorrido = agora - e["t0"]
    cur = e["etapa"]
    if cur < 0:
        return {"etapa": -1, "pct": 0, "texto": "Iniciando", "restante": None, "decorrido": int(decorrido)}
    r, dur = e["ratios"], e["dur"]

    def previsto(k):
        if k in e["skip"]:
            return 0.0
        return r["render"] * max(e["qtd"], 1) if k == 3 else r[str(k)] * dur

    sub, no_etapa = e["sub"], agora - e["t_etapa"]
    if sub > 0.03 and no_etapa > 5:
        resta = no_etapa * (1 - sub) / sub          # ritmo real desta etapa
    else:
        resta = previsto(cur) * (1 - sub)
    resta += sum(previsto(k) for k in range(cur + 1, 4))
    pct = min(99, int(100 * decorrido / (decorrido + resta))) if decorrido + resta > 0 else 0
    e["pct_max"] = max(e["pct_max"], pct)            # a barra nunca anda para trás
    return {"etapa": cur, "pct": e["pct_max"], "texto": e["texto"],
            "restante": int(resta), "decorrido": int(decorrido)}


def aprender():
    """Guarda o ritmo desta execução para estimar melhor as próximas."""
    e = _est
    r, novo = e["ratios"], {}
    for k in (0, 1, 2):
        if k not in e["skip"] and k in e["feitos"] and e["dur"] > 0:
            novo[str(k)] = round(0.5 * r[str(k)] + 0.5 * e["feitos"][k] / e["dur"], 5)
    if 3 in e["feitos"] and e["total"]:
        novo["render"] = round(0.5 * r["render"] + 0.5 * e["feitos"][3] / e["total"], 2)
    if novo:
        TEMPOS.write_text(json.dumps({**r, **novo}))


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
        job.update(rodando=True, log=[], titulo=titulo, fim=0, ok=None, parado=False,
                   progresso={"etapa": -1, "pct": 0, "texto": "Iniciando", "restante": None, "decorrido": 0})
        pedido = any("pedido.py" in str(x) for x in cmd)
        so_render = pedido or any(("refazer.py" in str(x) or "texto.py" in str(x)) for x in cmd)
        if pedido:
            qtd = 1
        elif so_render:
            qtd = len([x for x in str(cmd[-1]).split(",") if x]) or 5
        else:
            qtd = int(cmd[cmd.index("--qtd") + 1]) if "--qtd" in cmd else 5
        _est.clear()
        _est.update(_novo_est(so_render, qtd))
        if pedido:
            _est["skip"] = {0, 1}   # só a busca da IA e a renderização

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
                if l and not acompanhar(l) and not l.startswith("objc["):
                    job["log"].append(l)
                buf = ""
            else:
                buf += ch
        if buf.strip():
            acompanhar(buf.strip()) or job["log"].append(buf.strip())
        p.wait()
        _etapa(99)
        ok = p.returncode == 0
        if ok:
            aprender()
        job.update(rodando=False, fim=time.time(), ok=ok, proc=None,
                   progresso={"etapa": 4 if ok else job["progresso"].get("etapa", -1), "pct": 100 if ok else _est.get("pct_max", 0),
                              "texto": "Concluído" if ok else "Interrompido", "restante": 0,
                              "decorrido": int(time.time() - _est["t0"])})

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
                if c.get("excluido"):
                    continue
                f = d / f"short_{i:02d}.mp4"
                t = d / f"short_{i:02d}.txt"
                th = d / f"thumb_{i:02d}.jpg"
                shorts.append({"i": i, "texto": t.read_text() if t.exists() else "", "arquivo": f.name if f.exists() else None,
                               "v": int(f.stat().st_mtime) if f.exists() else 0,
                               "thumb": th.name if th.exists() else None, "capa": f"capa_{i:02d}.jpg" if th.exists() else None,
                               "tv": int(th.stat().st_mtime) if th.exists() else 0, **c})
            try:
                meta = json.loads((d / "meta.json").read_text())
            except (OSError, ValueError):
                meta = {}
            out.append({"nome": d.name, "shorts": shorts, "fonte": meta.get("fonte", "Arial Black"),
                        "sync": meta.get("sync", 0),
                        "filme": meta.get("filme") or nome_do_filme(meta.get("video", "")),
                        "onde": meta.get("onde", ""), "vol_voz": meta.get("vol_voz", 0),
                        "vol_musica": meta.get("vol_musica", 0), "filtro": meta.get("filtro", "Nenhum")})
    return out


def nome_do_filme(video):
    import gerador
    return gerador.nome_filme(Path(video).stem)


def nomes_fontes():
    import gerador
    return list(gerador.listar_fontes())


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
        if self.path.startswith("/api/legendas?"):
            q = parse_qs(urlparse(self.path).query)
            pasta = (SAIDA / q.get("pasta", [""])[0]).resolve()
            if SAIDA.resolve() not in pasta.parents or not (pasta / "selecao.json").exists():
                return self._json({"erro": "pasta"}, 400)
            try:
                import gerador
                return self._json(gerador.legendas_do_short(pasta, int(q.get("i", ["1"])[0])))
            except (ValueError, IndexError, OSError):
                return self._json({"erro": "legendas indisponíveis"}, 400)
        if self.path.startswith("/api/original?"):   # vídeo de origem, sem legendas (prévia ao editar legendas)
            q = parse_qs(urlparse(self.path).query)
            pasta = (SAIDA / q.get("pasta", [""])[0]).resolve()
            try:
                f = Path(json.loads((pasta / "meta.json").read_text())["video"])
            except (OSError, ValueError, KeyError):
                f = None
            if SAIDA.resolve() not in pasta.parents or not f or not f.is_file():
                return self._json({"erro": "não encontrado"}, 404)
            return self.servir(f)
        if self.path.startswith("/api/fonte-arquivo?"):   # para a prévia das legendas usar a mesma fonte
            import gerador
            nome = parse_qs(urlparse(self.path).query).get("nome", [""])[0]
            arq = gerador.listar_fontes().get(nome)
            if not arq or not Path(arq).is_file():
                return self._json({"erro": "não encontrado"}, 404)
            b = Path(arq).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "font/ttf")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "max-age=3600")
            self.end_headers()
            return self.wfile.write(b)
        if self.path.startswith("/api/previa?"):
            q = parse_qs(urlparse(self.path).query)
            pasta = (SAIDA / q.get("pasta", [""])[0]).resolve()
            if SAIDA.resolve() not in pasta.parents or not (pasta / "selecao.json").exists():
                return self._json({"erro": "pasta"}, 400)
            try:
                import gerador
                meta = json.loads((pasta / "meta.json").read_text())
                itens = json.loads((pasta / "selecao.json").read_text())
                vivos = [c for c in itens if not c.get("excluido")]
                c = dict(itens[int(q.get("i", ["1"])[0]) - 1] if q.get("i") else
                         (vivos[0] if vivos else {"inicio": 60.0, "fim": 120.0, "comentario": "Exemplo de comentário"}))
                segs = json.loads((pasta / "transcricao.json").read_text())
                words = [w for sg in segs for w in sg["words"]]
                gerador.definir_fonte(meta.get("fonte"))
                png = pasta / ".previa.png"
                gerador.previa(Path(meta["video"]), c, words, png, meta.get("modo", "fundo"), meta)
                b = png.read_bytes()
            except Exception:
                return self._json({"erro": "prévia indisponível"}, 500)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return self.wfile.write(b)
        if self.path == "/api/estado":
            self._json({"fontes": nomes_fontes(), "job": {"rodando": job["rodando"], "titulo": job["titulo"],
                                "log": job["log"][-200:], "ok": job["ok"], "parado": job.get("parado", False),
                                "progresso": progresso_atual()},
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
        self.servir(f)

    def servir(self, f):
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
        self.send_header("Content-Type", mimetypes.guess_type(f.name)[0] or "application/octet-stream")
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
            qtd = max(1, min(20, int(d.get("qtd") or 5)))
            mn = max(10, min(120, int(d.get("min") or 60)))
            mx = max(mn, min(180, int(d.get("max") or 60)))
            cmd = [PY, "-u", "gerador.py", str(v), "--sem-abrir",
                   "--qtd", str(qtd), "--min", str(mn), "--max", str(mx),
                   "--modelo-whisper", d.get("modelo", "medium"),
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
        if self.path == "/api/fonte/adicionar":
            import base64
            import binascii
            import gerador
            from PIL import ImageFont
            nome = Path(str(d.get("nome", ""))).name
            ext = Path(nome).suffix.lower()
            try:
                dados = base64.b64decode(d.get("dados", ""), validate=True)
            except (binascii.Error, ValueError):
                return self._json({"erro": "arquivo inválido"}, 400)
            if ext not in (".ttf", ".otf") or not 1000 < len(dados) < 20_000_000:
                return self._json({"erro": "Use um arquivo .ttf ou .otf."}, 400)
            gerador.PASTA_FONTES.mkdir(exist_ok=True)
            destino = gerador.PASTA_FONTES / re.sub(r"[^\w .-]", "_", nome)
            destino.write_bytes(dados)
            try:
                ImageFont.truetype(str(destino), 40)
            except OSError:
                destino.unlink(missing_ok=True)
                return self._json({"erro": "Não consegui abrir essa fonte."}, 400)
            return self._json({"ok": True, "fonte": destino.stem})
        if self.path == "/api/fonte":
            pasta = (SAIDA / d["pasta"]).resolve()
            if SAIDA.resolve() not in pasta.parents or not (pasta / "meta.json").exists():
                return self._json({"erro": "pasta"}, 400)
            import gerador
            if d.get("fonte") not in gerador.listar_fontes():
                return self._json({"erro": "fonte"}, 400)
            mf = pasta / "meta.json"
            meta = json.loads(mf.read_text())
            meta["fonte"] = d["fonte"]
            mf.write_text(json.dumps(meta))
            return self._json({"ok": True})
        if self.path == "/api/ajustes":
            pasta = (SAIDA / d["pasta"]).resolve()
            if SAIDA.resolve() not in pasta.parents or not (pasta / "meta.json").exists():
                return self._json({"erro": "pasta"}, 400)
            import gerador
            mf = pasta / "meta.json"
            meta = json.loads(mf.read_text())
            for k in ("vol_voz", "vol_musica"):
                if k in d:
                    meta[k] = max(-20, min(20, int(d[k])))
            if "filtro" in d:
                if d["filtro"] not in gerador.FILTROS:
                    return self._json({"erro": "filtro"}, 400)
                meta["filtro"] = d["filtro"]
            mf.write_text(json.dumps(meta))
            return self._json({"ok": True})
        if self.path == "/api/sync":
            pasta = (SAIDA / d["pasta"]).resolve()
            if SAIDA.resolve() not in pasta.parents or not (pasta / "meta.json").exists():
                return self._json({"erro": "pasta"}, 400)
            mf = pasta / "meta.json"
            meta = json.loads(mf.read_text())
            meta["sync"] = round(max(-2.0, min(2.0, float(d["sync"]))), 2)
            mf.write_text(json.dumps(meta))
            return self._json({"ok": True})
        if self.path == "/api/excluir":
            pasta = (SAIDA / d["pasta"]).resolve()
            if SAIDA.resolve() not in pasta.parents or not (pasta / "selecao.json").exists():
                return self._json({"erro": "pasta"}, 400)
            if job["rodando"]:
                return self._json({"ok": False})
            sel = pasta / "selecao.json"
            itens = json.loads(sel.read_text())
            if d.get("todos"):
                alvo = list(range(1, len(itens) + 1))
            else:
                alvo = [int(d["i"])]
                if not 1 <= alvo[0] <= len(itens):
                    return self._json({"erro": "índice"}, 400)
            for i in alvo:
                itens[i - 1]["excluido"] = True   # mantém a numeração dos demais Shorts
                for ext in ("mp4", "txt"):
                    (pasta / f"short_{i:02d}.{ext}").unlink(missing_ok=True)
            sel.write_text(json.dumps(itens, ensure_ascii=False, indent=2))
            return self._json({"ok": True})
        if self.path == "/api/postagem":
            pasta = (SAIDA / d["pasta"]).resolve()
            if SAIDA.resolve() not in pasta.parents or not (pasta / "meta.json").exists():
                return self._json({"erro": "pasta"}, 400)
            mf = pasta / "meta.json"
            meta = json.loads(mf.read_text())
            meta["filme"] = str(d.get("filme", "")).strip()[:120]
            meta["onde"] = str(d.get("onde", "")).strip()[:300]
            mf.write_text(json.dumps(meta))
            garantir_ollama()
            ok = iniciar_job("Atualizando os textos de postagem", [PY, "-u", "texto.py", str(pasta)])
            return self._json({"ok": ok})
        if self.path == "/api/thumb":
            pasta = (SAIDA / d["pasta"]).resolve()
            if SAIDA.resolve() not in pasta.parents or not (pasta / "selecao.json").exists():
                return self._json({"erro": "pasta"}, 400)
            try:
                import gerador
                i = int(d["i"])
                meta = json.loads((pasta / "meta.json").read_text())
                c = json.loads((pasta / "selecao.json").read_text())[i - 1]
                gerador.definir_fonte(meta.get("fonte"))
                gerador.thumbnails(Path(meta["video"]), c, pasta, i, meta.get("modo", "fundo"), meta)
            except Exception as e:
                return self._json({"erro": f"Não consegui gerar a thumbnail: {e}"}, 500)
            return self._json({"ok": True})
        if self.path == "/api/pedido":
            pasta = (SAIDA / d["pasta"]).resolve()
            desc = str(d.get("descricao", "")).strip()[:300]
            if SAIDA.resolve() not in pasta.parents or not (pasta / "transcricao.json").exists():
                return self._json({"erro": "pasta"}, 400)
            if len(desc) < 3:
                return self._json({"erro": "Descreva a cena."}, 400)
            inicio = ""
            if str(d.get("inicio", "")).strip():
                m = re.fullmatch(r"(?:(\d+):)?(\d{1,3}):(\d{1,2})|(\d+)", str(d["inicio"]).strip())
                if not m:
                    return self._json({"erro": "Início inválido. Use minuto:segundo, por exemplo 70:30."}, 400)
                inicio = str(int(m[4])) if m[4] else str(int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3]))
            garantir_ollama()
            ok = iniciar_job("Procurando a cena pedida" if not inicio else "Criando o Short",
                             [PY, "-u", "pedido.py", str(pasta), desc, str(d.get("min") or 60), str(d.get("max") or 60), inicio])
            return self._json({"ok": ok})
        if self.path == "/api/renderizar":
            pasta = (SAIDA / d["pasta"]).resolve()
            if SAIDA.resolve() not in pasta.parents:
                return self._json({"erro": "pasta"}, 400)
            qs = ",".join(str(int(x)) for x in d.get("indices", []))
            ok = iniciar_job("Renderizando de novo", [PY, "-u", "refazer.py", str(pasta), qs])
            return self._json({"ok": ok})
        if self.path in ("/api/legendas", "/api/legendas/restaurar"):
            pasta = (SAIDA / d["pasta"]).resolve()
            if SAIDA.resolve() not in pasta.parents or not (pasta / "selecao.json").exists():
                return self._json({"erro": "pasta"}, 400)
            arq = pasta / "legendas.json"
            todas = json.loads(arq.read_text()) if arq.exists() else {}
            if self.path.endswith("restaurar"):
                todas.pop(str(int(d["i"])), None)
            else:
                todas[str(int(d["i"]))] = [
                    {"ini": float(g["ini"]), "fim": float(g["fim"]), "texto": str(g["texto"])[:40]}
                    for g in d["grupos"]]
            arq.write_text(json.dumps(todas, ensure_ascii=False, indent=1))
            return self._json({"ok": True})
        if self.path == "/api/parar":
            if job["proc"]:
                job["parado"] = True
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
