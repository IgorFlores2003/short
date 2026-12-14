#!/usr/bin/env python3
"""Gerador de Shorts local: Whisper + PySceneDetect + Ollama + FFmpeg + Pillow.

Uso:
    python gerador.py [video.mp4] [--qtd 5] [--min 60] [--max 60] [--modelo-whisper medium]
Sem argumento de vídeo, abre o seletor de arquivos do macOS.
"""
import argparse
import json
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
OLLAMA = "http://localhost:11434"
FONT_BOLD = "/System/Library/Fonts/Supplemental/Arial Black.ttf"
VIDEO_Y_CENTER = 1000   # centro vertical do vídeo no quadro 1080x1920
BAND_TOP, BAND_PAD = 170, 40
SUB_Y = 1420            # posição das legendas


# ---------------------------------------------------------------- utilidades
def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


def escolher_video():
    script = 'POSIX path of (choose file with prompt "Escolha o vídeo" of type {"public.movie"})'
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("Nenhum vídeo selecionado.")
    return Path(r.stdout.strip())


def duracao(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout
    return float(out.strip())


def dimensoes(path):
    out = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
               "stream=width,height", "-of", "csv=p=0", str(path)],
              capture_output=True, text=True).stdout
    w, h = out.strip().split(",")[:2]
    return int(w), int(h)


# ------------------------------------------------- nomes próprios e limpeza
import difflib
import unicodedata

NOMES_PADRAO = Path(__file__).parent / "nomes.txt"


def norm(t):
    t = unicodedata.normalize("NFKD", t)
    return "".join(c for c in t if not unicodedata.combining(c)).lower()


def sem_emoji(t):
    """Remove emojis e símbolos; mantém letras, números e pontuação comum."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s.,!?:;'\"()%\-–—…/&+]|_", "", t)).strip()


class Glossario:
    """Nomes próprios (um por linha) e correções 'errado=certo'. Linhas com # são comentários."""

    def __init__(self, *textos):
        self.nomes, self.alias = [], {}
        for txt in textos:
            for l in (txt or "").replace(",", "\n").splitlines():
                l = l.split("#")[0].strip()
                if not l:
                    continue
                if "=" in l:
                    a, b = (x.strip() for x in l.split("=", 1))
                    if a and b:
                        self.alias[norm(a)] = b
                        self.nomes.append(b)
                else:
                    self.nomes.append(l)
        self.tokens = {}
        for n in self.nomes:
            for t in re.split(r"[\s]+", n):
                if len(t) >= 4:
                    self.tokens.setdefault(norm(t), t)

    @classmethod
    def carregar(cls, *extras):
        base = NOMES_PADRAO.read_text() if NOMES_PADRAO.exists() else ""
        return cls(base, *extras)

    def lista(self):
        return ", ".join(dict.fromkeys(self.nomes))

    def corrigir(self, palavra):
        m = re.match(r"^(\W*)(.*?)(\W*)$", palavra, re.S)
        pre, core, pos = m.groups()
        if len(core) < 3:
            return palavra
        n = norm(core)
        if n in self.alias:
            return pre + self.alias[n] + pos
        if not core[0].isupper():
            return palavra  # minúscula: só corrige por apelido explícito (evita mexer em "pedra", "fofo"...)
        if n in self.tokens:
            return pre + self.tokens[n] + pos
        if len(n) < 4:
            return palavra
        melhor, r = None, 0
        for k, v in self.tokens.items():
            rr = difflib.SequenceMatcher(None, n, k).ratio()
            if rr > r:
                melhor, r = v, rr
        # nome próprio costuma vir com inicial maiúscula; minúscula só com quase certeza
        limite = 0.88
        return pre + melhor + pos if melhor and r >= limite else palavra

    def eh_nome(self, palavra):
        return norm(re.sub(r"\W", "", palavra)) in self.tokens

    def unir(self, toks):
        """Une duas palavras seguidas que formam um nome ('Draco mal foi' -> 'Draco Malfoy').
        Só une se a palavra anterior já for um nome, para não mexer em 'o mal foi derrotado'.
        Devolve lista de (texto, quantidade_de_palavras_consumidas)."""
        saida, i = [], 0
        while i < len(toks):
            if i + 1 < len(toks) and saida and self.eh_nome(saida[-1][0]):
                a = re.match(r"^(\W*)(.*?)(\W*)$", toks[i], re.S)
                b = re.match(r"^(\W*)(.*?)(\W*)$", toks[i + 1], re.S)
                junto = a.group(2) + b.group(2)
                if len(a.group(2)) >= 3 and len(b.group(2)) >= 3 and not a.group(3).strip(",.;:!?") and len(junto) >= 5:
                    novo = self.corrigir(junto[0].upper() + junto[1:])
                    if norm(novo) != norm(junto) or self.eh_nome(novo):
                        if self.eh_nome(novo):
                            saida.append((a.group(1) + novo + b.group(3), 2))
                            i += 2
                            continue
            saida.append((toks[i], 1))
            i += 1
        return saida

    def corrigir_texto(self, texto):
        toks = [self.corrigir(t) for t in texto.split()]
        return " ".join(t for t, _ in self.unir(toks))


def corrigir_segs(segs, glos):
    for s in segs:
        s["text"] = sem_emoji(glos.corrigir_texto(s["text"]))
        ws = [{**w, "w": glos.corrigir(w["w"])} for w in s["words"]]
        novas, k = [], 0
        for texto, n in glos.unir([w["w"] for w in ws]):
            novas.append({"w": sem_emoji(texto) or texto, "start": ws[k]["start"], "end": ws[k + n - 1]["end"]})
            k += n
        s["words"] = novas
    return segs


# ------------------------------------------------------------- 1. transcrição
def transcrever(video, modelo, cache, glos=None):
    if cache.exists():
        print("• Transcrição em cache, reutilizando.")
        return json.loads(cache.read_text())
    from faster_whisper import WhisperModel
    print(f"• Transcrevendo com Whisper ({modelo})... (o 1º uso baixa o modelo)")
    m = WhisperModel(modelo, device="cpu", compute_type="int8")
    audio = np.frombuffer(run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-vn", "-ac", "1",
                               "-ar", "16000", "-f", "f32le", "-"], capture_output=True).stdout,
                          dtype=np.float32)
    segs, info = m.transcribe(audio, language="pt", word_timestamps=True,
                              vad_filter=True, beam_size=5,
                              initial_prompt=("Nomes próprios neste vídeo: " + glos.lista() + ".")
                              if glos and glos.nomes else None)
    total = info.duration
    out = []
    for s in segs:
        out.append({"start": s.start, "end": s.end, "text": s.text.strip(),
                    "words": [{"w": w.word.strip(), "start": w.start, "end": w.end}
                              for w in (s.words or []) if w.word.strip()]})
        print(f"\r  {min(s.end / total, 1):4.0%}", end="", flush=True)
    print()
    cache.write_text(json.dumps(out, ensure_ascii=False))
    return out


# ------------------------------------------------------------------ 2. cenas
def detectar_cenas(video, cache):
    if cache.exists():
        print("• Cenas em cache, reutilizando.")
        return json.loads(cache.read_text())
    import threading
    from scenedetect import ContentDetector, SceneManager, open_video
    print("• Detectando cenas (PySceneDetect)...", flush=True)
    vs = open_video(str(video))
    sm = SceneManager()
    sm.add_detector(ContentDetector(threshold=27))
    total = max(vs.duration.get_seconds(), 1.0)
    fim = threading.Event()

    def mostrar():
        ult = -1
        while not fim.wait(2):
            pct = int(min(vs.position.get_seconds() / total, 1) * 100)
            if pct != ult:
                ult = pct
                print(f"\r  cenas {pct}%", end="", flush=True)

    threading.Thread(target=mostrar, daemon=True).start()
    sm.detect_scenes(vs, frame_skip=1)  # analisa 1 a cada 2 quadros: ~2x mais rápido
    fim.set()
    cortes = [c[0].get_seconds() for c in sm.get_scene_list()][1:]
    cache.write_text(json.dumps(cortes))
    print(f"\n  {len(cortes)} cortes de cena.")
    return cortes


# ------------------------------------------------------------------- 3. LLM
MODELO_IA = "qwen2.5:7b"


def ollama_json(prompt, modelo=None):
    modelo = modelo or MODELO_IA
    try:
        r = requests.post(f"{OLLAMA}/api/chat", timeout=600, json={
            "model": modelo, "stream": False, "format": "json",
            "options": {"temperature": 0.2, "num_ctx": 8192},
            "messages": [{"role": "user", "content": prompt}]})
        r.raise_for_status()
    except requests.ConnectionError:
        sys.exit("Ollama não está rodando. Abra o app Ollama ou rode: ollama serve")
    txt = r.json()["message"]["content"]
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}|\[.*\]", txt, re.S)
        return json.loads(m.group(0)) if m else {}


def mmss(t):
    return f"{int(t // 60):02d}:{int(t % 60):02d}"


def janelas(segs, tam=600):
    atual, ini = [], None
    for s in segs:
        if ini is None:
            ini = s["start"]
        if s["start"] - ini > tam and atual:
            yield atual
            atual, ini = [], s["start"]
        atual.append(s)
    if atual:
        yield atual


def janelas_sobrepostas(segs, tam=300, passo=240):
    """Janelas de ~5 min com 1 min de sobreposição, para a IA enxergar mais detalhe."""
    if not segs:
        return
    t, fim = segs[0]["start"], segs[-1]["end"]
    while t < fim:
        jan = [s for s in segs if t <= s["start"] < t + tam]
        if jan:
            yield jan
        t += passo


def sinais(c, segs, cortes, energia, glob):
    """Sinais objetivos de um trecho: energia do áudio, picos, cortes, fala e pontuação."""
    ini, fim = c["inicio"], c["fim"]
    dur = max(fim - ini, 1.0)
    e = energia[int(ini):int(fim)] if len(energia) else np.zeros(1)
    e = e if len(e) else np.zeros(1)
    ss = [s for s in segs if ini <= s["start"] < fim]
    texto = " ".join(s["text"] for s in ss)
    palavras = max(len(texto.split()), 1)
    return {
        "energia": float(e.mean() / glob["mediana"]),
        "pico": float(np.percentile(e, 95) / glob["p90"]),
        "cortes": sum(1 for x in cortes if ini <= x < fim) / dur,
        "fala": palavras / dur,
        "pontuacao": (texto.count("!") + texto.count("?")) / palavras * 100,
    }


PESOS_SINAIS = {"energia": 0.35, "pico": 0.20, "cortes": 0.15, "fala": 0.10, "pontuacao": 0.20}


def nota_sinais(cands):
    """Converte cada sinal em ranking percentual entre os candidatos e pondera (0 a 10)."""
    n = len(cands)
    for c in cands:
        c["h"] = 5.0
    if n < 2:
        return
    for k, w in PESOS_SINAIS.items():
        vals = [c["sinais"][k] for c in cands]
        for c in cands:
            c["h"] = c.get("h_acc", 0.0)
            c["h_acc"] = c["h"] + w * sum(v < c["sinais"][k] for v in vals) / (n - 1)
    for c in cands:
        c["h"] = round(c.pop("h_acc") * 10, 2)


def energia_por_segundo(video, cache):
    if cache.exists():
        return np.load(cache)
    raw = run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "8000",
               "-f", "f32le", "-"], capture_output=True).stdout
    a = np.frombuffer(raw, dtype=np.float32)
    n = len(a) // 8000
    e = np.sqrt((a[:n * 8000].reshape(n, 8000) ** 2).mean(axis=1)) if n else np.zeros(1, np.float32)
    np.save(cache, e)
    return e


def candidatos(segs, mn, mx, glos, energia, qtd):
    """1ª passada: a IA sugere momentos em janelas de 5 min (só nas janelas mais 'quentes')."""
    jans = list(janelas_sobrepostas(segs))
    glob = {"mediana": float(np.median(energia[energia > 0])) if (energia > 0).any() else 1.0,
            "p90": float(np.percentile(energia, 90)) or 1.0}

    def calor(j):
        e = energia[int(j[0]["start"]):int(j[-1]["end"])]
        txt = " ".join(s["text"] for s in j)
        return (float(e.mean()) / glob["mediana"] if len(e) else 0) + (txt.count("!") + txt.count("?")) / 20

    manter = max(qtd * 4, (len(jans) + 1) // 2)
    jans = sorted(sorted(jans, key=calor, reverse=True)[:manter], key=lambda j: j[0]["start"])
    print(f"  analisando {len(jans)} trechos mais intensos do vídeo...")
    cands = []
    for k, jan in enumerate(jans, 1):
        texto = "\n".join(f"[{s['start']:.1f}] {s['text']}" for s in jan)
        prompt = f"""Você é editor de Shorts/Reels virais em português do Brasil.
Abaixo está a transcrição de um trecho de vídeo, com o tempo em segundos entre colchetes.
Encontre até 3 momentos com MAIOR potencial de viralizar: conflito, confronto, revelação, reviravolta, piada,
frase marcante, emoção forte ou tensão que se resolve. Cada momento deve:
- ter entre {mn} e {mx} segundos, começar no início de uma frase e terminar quando a ideia fecha;
- prender nos 3 primeiros segundos (começar já no ponto interessante, nunca em explicação ou apresentação);
- fazer sentido sozinho para quem nunca viu o resto.
Ignore trechos neutros, apresentações, créditos e conversa sem conflito.
Responda APENAS JSON: {{"trechos":[{{"inicio":segundos,"fim":segundos,"nota":0-10}}]}}

TRANSCRIÇÃO:
{texto}"""
        print(f"\r  janela {k}/{len(jans)}", end="", flush=True)
        res = ollama_json(prompt)
        itens = res.get("trechos", []) if isinstance(res, dict) else res
        for t in itens:
            try:
                cands.append({"inicio": float(t["inicio"]), "fim": float(t["fim"]),
                              "nota": float(t.get("nota", 5)), "comentario": ""})
            except (KeyError, TypeError, ValueError):
                continue
    print()
    return cands, glob


def avaliar(c, segs, glos):
    """2ª passada: juiz crítico lê o trecho já recortado, dá notas por critério e escreve o comentário."""
    ss = [s for s in segs if c["inicio"] <= s["start"] < c["fim"]]
    texto = "\n".join(f"[{s['start'] - c['inicio']:.0f}s] {s['text']}" for s in ss)
    prompt = f"""Você avalia trechos de filmes e vídeos para Shorts, em português do Brasil. Seja CRÍTICO e exigente.
Trecho ({c['fim'] - c['inicio']:.0f} segundos), com o tempo relativo entre colchetes:
{texto}

Dê notas de 0 a 10 para: gancho (os 3 primeiros segundos prendem?), emocao (tensão, surpresa, emoção forte),
humor, reviravolta (revelação, conflito ou mudança), autonomia (dá para entender sem ter visto o resto?).
Nota 8 ou mais só para trechos realmente excepcionais. Conversa neutra, explicação ou apresentação fica abaixo de 5.
"motivo": uma frase curta explicando a nota.
Responda APENAS JSON: {{"gancho":0,"emocao":0,"humor":0,"reviravolta":0,"autonomia":0,"motivo":""}}"""
    r = ollama_json(prompt)
    if not isinstance(r, dict):
        r = {}

    def n(k):
        try:
            return max(0.0, min(10.0, float(r.get(k, 4))))
        except (TypeError, ValueError):
            return 4.0
    c["notas"] = {k: n(k) for k in ("gancho", "emocao", "humor", "reviravolta", "autonomia")}
    c["ia"] = round(0.25 * c["notas"]["gancho"] + 0.25 * c["notas"]["emocao"] + 0.15 * c["notas"]["humor"]
                    + 0.15 * c["notas"]["reviravolta"] + 0.20 * c["notas"]["autonomia"], 2)
    c["comentario"] = "Olha só isso"
    c["motivo"] = str(r.get("motivo", "")).strip()[:160]
    return c


def ajustar(c, segs, cortes, mn, mx, total):
    """Encaixa o trecho em limites de frase e de cena."""
    i_seg = min(range(len(segs)), key=lambda k: abs(segs[k]["start"] - c["inicio"]))
    ini = segs[i_seg]["start"]
    fim_anterior = segs[i_seg - 1]["end"] if i_seg else 0.0
    for x in cortes:  # só recua para um corte de cena se isso não pegar a fala anterior
        if fim_anterior <= x <= ini and ini - x < 1.0:
            ini = x
    fins = [s["end"] for s in segs if s["end"] > ini + mn * 0.9]
    alvo = c["fim"]
    cand = [f for f in fins if f - ini <= mx]
    if not cand:
        return None
    # duração pedida quase fixa (mín ≈ máx): usa o fim de frase mais longo que cabe, em vez de ficar bem abaixo
    fim = max(cand) if mx - mn <= 10 else min(cand, key=lambda f: abs(f - alvo))
    prox = min((s["start"] for s in segs if s["start"] >= fim), default=total)
    for x in cortes:  # só avança para um corte de cena se a fala já terminou
        if fim <= x <= min(fim + 1.0, prox):
            fim = x
    fim = min(fim + 0.35, total)
    return {**c, "inicio": ini, "fim": fim} if fim - ini >= mn * 0.9 else None


META = re.compile(r"contexto|nota|trecho|cena a seguir|falta|surpresa negativa|tens[aã]o crescente", re.I)
PARADAS = set("a o as os um uma de do da dos das em no na nos nas e é que se por para com mas ou já não sim eu você ele ela "
              "isso esse essa este esta aqui ali lá foi vai vou tá tem ter ser são está mais muito".split())


def comentar(c, segs, glos):
    """Escreve o comentário do Short numa chamada própria: 4 opções, escolhe a mais ligada ao trecho."""
    texto = " ".join(s["text"] for s in segs if c["inicio"] <= s["start"] < c["fim"])
    r = ollama_json(f"""Você escreve o comentário curto que aparece em destaque no topo de um Short de filme, em português do Brasil.
O que é dito no trecho: "{texto[:1200]}"

Escreva 4 opções diferentes de comentário. Regras:
- até 60 caracteres, tom de opinião, pergunta ou ironia que faz o espectador reagir;
- cada opção deve citar algo CONCRETO do trecho (uma fala, um objeto, uma ação ou uma pessoa);
- proibido: "tensão crescente", "surpresa", "falta contexto", "nota", "trecho", emoji, hashtag e explicar o que você está fazendo;
- nomes próprios, só estes e só se aparecerem no trecho (grafia exata): {glos.lista() or "nenhum"}.
Responda APENAS JSON: {{"opcoes":["...","...","...","..."]}}""")
    ops = r.get("opcoes", []) if isinstance(r, dict) else []
    palavras = {norm(w) for w in re.findall(r"\w{4,}", texto)} - PARADAS
    melhor, pontos = None, -1
    for o in ops:
        o = sem_emoji(glos.corrigir_texto(str(o))).strip(" \"'")
        if not o or len(o) > 80 or META.search(o):
            continue
        ligacao = len({norm(w) for w in re.findall(r"\w{4,}", o)} & palavras)
        if ligacao > pontos:
            melhor, pontos = o, ligacao
    c["comentario"] = melhor or "Olha só isso"
    return c


def sobreposto(a, b, lim=0.4):
    inter = min(a["fim"], b["fim"]) - max(a["inicio"], b["inicio"])
    return inter > lim * min(a["fim"] - a["inicio"], b["fim"] - b["inicio"])


def selecionar(segs, cortes, qtd, mn, mx, total, glos, energia):
    print("• IA local procurando os momentos com mais potencial...")
    brutos, glob = candidatos(segs, mn, mx, glos, energia, qtd)
    ajust = [a for a in (ajustar(c, segs, cortes, mn, mx, total) for c in brutos) if a]
    ajust.sort(key=lambda c: -c["nota"])
    unicos = []
    for c in ajust:  # tira duplicados vindos das janelas sobrepostas
        if not any(sobreposto(c, u) for u in unicos):
            unicos.append(c)
    for c in unicos:
        c["sinais"] = sinais(c, segs, cortes, energia, glob)
    nota_sinais(unicos)
    # só os mais promissores passam pelo juiz (economiza tempo)
    unicos.sort(key=lambda c: -(0.5 * c["nota"] + 0.5 * c["h"]))
    finalistas = unicos[:max(qtd * 3, 12)]
    print(f"• Juiz da IA avaliando {len(finalistas)} finalistas...")
    for k, c in enumerate(finalistas, 1):
        print(f"\r  avaliando {k}/{len(finalistas)}", end="", flush=True)
        avaliar(c, segs, glos)
        c["final"] = round(0.65 * c["ia"] + 0.35 * c["h"], 2)
    print()
    finalistas.sort(key=lambda c: -c["final"])
    escolhidos = []
    for c in finalistas:
        if all(not sobreposto(c, e, 0.0) for e in escolhidos):
            escolhidos.append(c)
        if len(escolhidos) == qtd:
            break
    print("• Escrevendo os comentários...")
    for c in escolhidos:
        comentar(c, segs, glos)
        print(f"  nota {c['final']:.1f} (IA {c['ia']:.1f} · áudio/ritmo {c['h']:.1f}) "
              f"{mmss(c['inicio'])}  {c['comentario']}")
    if not escolhidos:  # plano B: divide em blocos
        print("  IA não retornou trechos válidos; usando divisão automática.")
        passo = total / qtd
        for i in range(qtd):
            c = ajustar({"inicio": i * passo, "fim": i * passo + mx, "nota": 0,
                         "comentario": "Olha só isso"}, segs, cortes, mn, mx, total)
            if c:
                escolhidos.append(c)
    escolhidos.sort(key=lambda c: c["inicio"])  # ordem cronológica
    for c in escolhidos:
        c.pop("sinais", None)
    return escolhidos


# ------------------------------------------------------------ 4. imagens PIL
_S = "/System/Library/Fonts/Supplemental/"
FONTES = {  # nome mostrado -> arquivo
    "Arial Black": _S + "Arial Black.ttf",
    "Impact": _S + "Impact.ttf",
    "Arial Bold": _S + "Arial Bold.ttf",
    "Verdana Bold": _S + "Verdana Bold.ttf",
    "Trebuchet Bold": _S + "Trebuchet MS Bold.ttf",
    "Tahoma Bold": _S + "Tahoma Bold.ttf",
    "DIN Condensed": _S + "DIN Condensed Bold.ttf",
    "DIN Alternate": _S + "DIN Alternate Bold.ttf",
    "Georgia Bold": _S + "Georgia Bold.ttf",
    "Comic Sans Bold": _S + "Comic Sans MS Bold.ttf",
}
_fonte_atual = FONT_BOLD


PASTA_FONTES = Path(__file__).parent / "fontes"


def listar_fontes():
    """Fontes do sistema (FONTES) + as que você colocou na pasta fontes/ (.ttf/.otf). nome -> arquivo."""
    todas = dict(FONTES)
    if PASTA_FONTES.exists():
        for f in sorted(PASTA_FONTES.iterdir()):
            if f.suffix.lower() in (".ttf", ".otf") and not f.name.startswith("."):
                todas[f.stem] = str(f)
    return todas


def definir_fonte(nome):
    """Escolhe a fonte das legendas e da faixa pelo nome (inválido = padrão)."""
    global _fonte_atual
    arq = listar_fontes().get(nome or "")
    _fonte_atual = arq if arq and Path(arq).is_file() else FONT_BOLD


def fonte(tam):
    return ImageFont.truetype(_fonte_atual, tam)


def quebrar(texto, f, largura):
    d = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    linhas, atual = [], ""
    for p in texto.split():
        t = f"{atual} {p}".strip()
        if d.textlength(t, font=f) <= largura or not atual:
            atual = t
        else:
            linhas.append(atual)
            atual = p
    return linhas + ([atual] if atual else [])


def faixa_comentario(texto, destino):
    """Faixa branca com o comentário em preto, em PNG 1080 x altura."""
    texto = sem_emoji(texto) or "Olha só isso"
    f = fonte(62)
    linhas = quebrar(texto, f, W - 2 * 70)
    lh = 80
    altura = BAND_PAD * 2 + lh * len(linhas)
    im = Image.new("RGBA", (W, altura), (255, 255, 255, 255))
    d = ImageDraw.Draw(im)
    for i, l in enumerate(linhas):
        d.text((70, BAND_PAD + i * lh), l, font=f, fill=(15, 15, 15, 255))
    im.save(destino)


def agrupar_palavras(words, max_pal=3, max_car=18):
    grupos, g = [], []
    for w in words:
        if g and (len(g) >= max_pal or sum(len(x["w"]) for x in g) + len(w["w"]) > max_car
                  or w["start"] - g[-1]["end"] > 0.8):
            grupos.append(g)
            g = []
        g.append(w)
    if g:
        grupos.append(g)
    return grupos


def img_legenda(grupo, ativa, destino):
    palavras = [w["w"].upper() for w in grupo]
    d0 = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    tam = 78
    while True:  # reduz a fonte até caber inteira com margem de segurança (borda inclusa)
        f = fonte(tam)
        esp = d0.textlength(" ", font=f)
        larg = sum(d0.textlength(p, font=f) for p in palavras) + esp * (len(palavras) - 1)
        if larg + 2 * (tam // 9 + 4) <= W - 120 or tam <= 30:
            break
        tam -= 2
    borda = max(4, tam // 10)
    im = Image.new("RGBA", (W, 160), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x = (W - larg) / 2
    for i, p in enumerate(palavras):
        cor = (255, 221, 0, 255) if i == ativa else (255, 255, 255, 255)
        d.text((x, 30), p, font=f, fill=cor, stroke_width=borda, stroke_fill=(0, 0, 0, 255))
        x += d0.textlength(p, font=f) + esp
    im.save(destino)


def intervalos_de_fala(video, ini, fim):
    """Trechos em que há voz de fato (VAD Silero), em segundos relativos a ini. [] se falhar."""
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        audio = np.frombuffer(run(["ffmpeg", "-loglevel", "error", "-ss", f"{ini:.3f}", "-t", f"{fim - ini:.3f}",
                                   "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                                  capture_output=True).stdout, dtype=np.float32)
        ts = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=120, min_speech_duration_ms=80,
                                                     speech_pad_ms=30))
        return [(t["start"] / 16000, t["end"] / 16000) for t in ts]
    except Exception:
        return []


def alinhar_com_fala(rel, fala, margem=0.6):
    """Ajusta o tempo de cada palavra à voz real: o Whisper costuma marcar o início antes (ou o fim depois)
    da fala. Início em silêncio -> vai para o começo da próxima fala; fim em silêncio -> volta ao fim da anterior."""
    if not fala:
        return rel
    out, ult = [], 0.0
    for w in rel:
        s, e = w["start"], w["end"]
        if not any(a <= s <= b for a, b in fala):
            prox = [a for a, _ in fala if s < a <= s + margem]
            if prox:
                s = prox[0]
        if not any(a <= e <= b for a, b in fala):
            ant = [b for _, b in fala if e - margem <= b < e]
            if ant and ant[-1] > s + 0.05:
                e = ant[-1]
        s = max(s, ult)
        e = max(e, s + 0.08)
        out.append({**w, "start": s, "end": e})
        ult = s
    return out


def grupos_de_palavras(words, ini, fim, video=None, sync=0.0):
    """Agrupa as palavras faladas entre ini e fim em legendas (tempos relativos ao início do Short).
    Com video, alinha os tempos à voz real; sync (s) desloca tudo (negativo = legenda mais cedo)."""
    rel = [{**w, "start": w["start"] - ini, "end": w["end"] - ini} for w in words if ini <= w["start"] < fim]
    if video is not None:
        rel = alinhar_com_fala(rel, intervalos_de_fala(video, ini, fim))
    if sync:
        rel = [{**w, "start": max(0.0, w["start"] + sync), "end": max(0.05, w["end"] + sync)} for w in rel]
    return agrupar_palavras(rel)


def grupos_para_json(grupos):
    return [{"ini": round(g[0]["start"], 2), "fim": round(g[-1]["end"], 2),
             "texto": " ".join(w["w"] for w in g)} for g in grupos]


def grupos_editados(legs):
    """Legendas editadas pelo usuário [{ini, fim, texto}] -> grupos de palavras com tempo distribuído."""
    saida = []
    for l in legs:
        pal = sem_emoji(str(l.get("texto", ""))).strip()[:40].split()
        if not pal:
            continue  # texto apagado = legenda removida
        ini = float(l["ini"])
        fim = max(float(l["fim"]), ini + 0.3)
        passo = (fim - ini) / len(pal)
        saida.append([{"w": p, "start": ini + k * passo, "end": ini + (k + 1) * passo}
                      for k, p in enumerate(pal)])
    return saida


def legendas_do_short(pasta, i):
    """Legendas de um Short (as editadas em legendas.json ou as da transcrição) + onde o corte começa e quanto dura."""
    pasta = Path(pasta)
    arq = pasta / "legendas.json"
    salvas = json.loads(arq.read_text()).get(str(i)) if arq.exists() else None
    extra = (pasta / "nomes.txt").read_text() if (pasta / "nomes.txt").exists() else ""
    glos = Glossario.carregar(extra)
    segs = corrigir_segs(json.loads((pasta / "transcricao.json").read_text()), glos)
    words = [w for s in segs for w in s["words"]]
    c = json.loads((pasta / "selecao.json").read_text())[int(i) - 1]
    try:
        meta = json.loads((pasta / "meta.json").read_text())
    except (OSError, ValueError):
        meta = {}
    video = Path(meta["video"]) if meta.get("video") and Path(meta["video"]).is_file() else None
    fim = fim_limpo(c["inicio"], c["fim"], words, duracao(video) if video else None, meta.get("mx"))
    corte = {"inicio": c["inicio"], "duracao": round(fim - c["inicio"], 2)}
    if salvas is not None:
        return {"grupos": salvas, "editado": True, **corte}
    grupos = grupos_de_palavras(words, c["inicio"], fim, video, float(meta.get("sync", 0)))
    return {"grupos": grupos_para_json(grupos), "editado": False, **corte}


def trilha_legendas(grupos, ini, fim, pasta):
    """Cria um concat do ffmpeg: PNG de legenda (ou transparente) por intervalo."""
    vazio = pasta / "vazio.png"
    Image.new("RGBA", (W, 160), (0, 0, 0, 0)).save(vazio)
    eventos = []  # (t0, t1, arquivo)
    n = 0
    for g in grupos:
        for i, w in enumerate(g):
            t0 = max(0.0, w["start"])
            t1 = g[i + 1]["start"] if i + 1 < len(g) else w["end"] + 0.15
            p = pasta / f"leg{n:04d}.png"
            img_legenda(g, i, p)
            eventos.append((t0, max(t1, t0 + 0.05), p))
            n += 1
    linhas, t = [], 0.0
    for t0, t1, p in eventos:
        if t0 > t + 0.01:
            linhas.append((vazio, t0 - t))
        linhas.append((p, t1 - t0))
        t = t1
    total = fim - ini
    linhas.append((vazio, max(0.1, total - t + 0.5)))
    lista = pasta / "legendas.txt"
    with lista.open("w") as f:
        for p, dur in linhas:
            f.write(f"file '{p}'\nduration {dur:.3f}\n")
        f.write(f"file '{linhas[-1][0]}'\n")
    return lista


# ------------------------------------------------------ música e textos de postagem
PASTA_MUSICAS = Path(__file__).parent / "musicas"
EXT_AUDIO = {".mp3", ".m4a", ".wav", ".ogg", ".flac", ".aac"}


def faixas_musica():
    if not PASTA_MUSICAS.exists():
        return []
    return sorted(f for f in PASTA_MUSICAS.iterdir() if f.suffix.lower() in EXT_AUDIO)


def escolher_musica(modo, indice):
    """modo: 'auto' (alterna as faixas da pasta musicas/), 'nenhuma' ou nome de um arquivo."""
    if modo == "nenhuma":
        return None
    faixas = faixas_musica()
    if modo not in ("auto", "") and (PASTA_MUSICAS / modo).is_file():
        return PASTA_MUSICAS / modo
    return faixas[(indice - 1) % len(faixas)] if faixas else None


def dados_postagem(c, segs, glos, filme=""):
    """Título, descrição e hashtags para o YouTube Shorts (a IA escreve; você revisa)."""
    texto = " ".join(s["text"] for s in segs if c["inicio"] <= s["start"] < c["fim"])[:1500]
    r = ollama_json(f"""Você cria textos de postagem para YouTube Shorts em português do Brasil.
Trecho do vídeo: "{texto}"
Comentário já usado no vídeo: "{c['comentario']}"
Escreva: "titulo" (até 70 caracteres, curioso, sem clickbait enganoso, sem emoji),
"descricao" (1 ou 2 frases curtas sobre o que acontece, sem emoji),
"hashtags" (lista de 4 a 6 hashtags relevantes em português, sem espaços, sem emoji).
Nomes próprios (grafia exata): {glos.lista() or "nenhum"}. Cite só nomes que aparecem no trecho.
Responda APENAS JSON: {{"titulo":"","descricao":"","hashtags":["#..."]}}""")
    if not isinstance(r, dict):
        r = {}
    permitidos = {norm(w) for w in re.findall(r"\w+", texto + " " + c["comentario"])}
    for nome in glos.nomes:  # nome do glossário só vale se alguma parte dele foi dita no trecho
        partes_nome = [norm(t) for t in nome.split()]
        if any(t in permitidos for t in partes_nome):
            permitidos |= set(partes_nome)
    comuns = {"brasil", "shorts", "filme", "cena", "cinema", "viral", "magia", "bruxo", "bruxos"}

    def suspeito(txt, inicio_livre=True):
        """Nome próprio que a IA inventou: capitalizado, fora do trecho e do glossário."""
        for m in re.finditer(r"(?<![.!?]\s)(?<!^)\b([A-ZÀ-Ý][a-zà-ÿ]{2,})\b", txt):
            if norm(m.group(1)) not in permitidos:
                return True
        return False

    titulo = sem_emoji(glos.corrigir_texto(str(r.get("titulo", ""))))
    desc = sem_emoji(glos.corrigir_texto(str(r.get("descricao", ""))))
    if not titulo or suspeito(titulo):
        titulo = c["comentario"]
    if suspeito(desc):
        desc = c["comentario"]
    tags = []
    for h in (r.get("hashtags") or []):
        h = re.sub(r"[^\w]|_", "", str(h))
        partes = re.findall(r"[A-ZÀ-Ý][a-zà-ÿ]+|[a-zà-ÿ]+", h)
        if (len(h) > 2 and len(partes) <= 2 and not re.search(r"\d", h)
                and all(norm(x) in permitidos or norm(x) in comuns or len(x) <= 3 for x in partes)):
            tags.append("#" + h)
    tags = tags[:6]
    return {"titulo": titulo[:100], "descricao": desc, "tags": tags}


def nome_filme(stem):
    """Nome do filme a partir do nome do arquivo (tira 'comprimido', 'dublado', 'hd'... e os _)."""
    n = re.sub(r"(?i)\b(comprimido|completo|dublado|legendado|hd|4k|1080p|720p)\b", "", stem.replace("_", " "))
    return re.sub(r"\s+", " ", n).strip() or stem


def hashtags_fixas(filme):
    """Hashtags que valem para qualquer Short de filme + a do próprio filme (sem a palavra 'comprimido' etc.)."""
    nome = re.sub(r"(?i)\b(comprimido|completo|dublado|legendado|hd|4k|1080p|720p)\b", "", filme)
    nome = re.sub(r"[^\w ]|_", " ", nome).title().replace(" ", "")
    return ([f"#{nome}"] if len(nome) > 2 else []) + ["#CenasDeFilmes", "#Filmes", "#Shorts"]


def onde_assistir(filme, onde=""):
    """Texto de 'onde assistir': o que você informou ou um link de busca por onde o filme está disponível."""
    if onde.strip():
        return onde.strip()
    from urllib.parse import quote_plus
    return f"https://www.justwatch.com/br/busca?q={quote_plus(filme)}  (mostra em quais serviços o filme está hoje)"


def compor_postagem(d, filme, onde=""):
    """Texto final para colar no YouTube: título, descrição, onde assistir, direitos autorais e hashtags."""
    tags = list(dict.fromkeys(d.get("tags", []) + hashtags_fixas(filme)))[:10]
    return (f"{d['titulo']}\n\n{d['descricao']}\n\n"
            f"Cena do filme \"{filme}\". Assista ao filme completo: {onde_assistir(filme, onde)}\n\n"
            f"Direitos autorais: cena de \"{filme}\", © de seus respectivos detentores. Este Short é um recorte curto, "
            f"com comentário, publicado para divulgar a obra e sem fins comerciais, sem intenção de substituí-la. "
            f"Se você é detentor dos direitos e deseja a remoção, entre em contato.\n\n"
            f"{' '.join(tags)}\n")


def metadados(c, segs, glos, fonte, destino=None, onde=""):
    """Texto de postagem. Com destino (um .mp4), guarda também os dados em .json para recompor sem a IA."""
    d = dados_postagem(c, segs, glos, fonte)
    if destino is not None:
        Path(destino).with_suffix(".json").write_text(json.dumps(d, ensure_ascii=False, indent=1))
    return compor_postagem(d, fonte, onde)


# ----------------------------------------------------------- 5. render FFmpeg
def band_y(modo, sw, sh, faixa):
    """Posição vertical da faixa branca: colada no topo do vídeo (e não sobre o fundo desfocado).
    No modo 'preencher' o vídeo ocupa a tela toda, então fica na posição fixa."""
    if modo == "preencher":
        return BAND_TOP
    vh = int(round(sh * W / sw / 2) * 2)
    topo_video = max(0, VIDEO_Y_CENTER - vh // 2)
    return max(0, topo_video - Image.open(faixa).height)


def cadeia_base(modo, sw, sh, filtro):
    """Parte do filtro ffmpeg que enquadra o vídeo em 1080x1920 e aplica o filtro de cor.
    Devolve (cadeia, rótulo da saída)."""
    if modo == "preencher":   # corta o centro para ocupar 1080x1920 inteiro
        cadeia = f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}[base]"
    else:                      # fundo desfocado + vídeo inteiro no meio
        vh = int(round(sh * W / sw / 2) * 2)
        y = max(0, VIDEO_Y_CENTER - vh // 2)
        cadeia = (f"[0:v]split[a][b];"
                  f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                  f"boxblur=30:5,eq=brightness=-0.15[bg];"
                  f"[b]scale={W}:{vh}[fg];[bg][fg]overlay=0:{y}[base]")
    if filtro:
        return cadeia + f";[base]{filtro}[basef]", "basef"
    return cadeia, "base"


FILTROS = {  # nome mostrado -> filtro ffmpeg aplicado só ao vídeo (não às legendas e à faixa)
    "Nenhum": "",
    "Quente": "colorbalance=rs=.08:gs=.02:bs=-.08:rm=.06:bm=-.06,eq=saturation=1.1",
    "Frio": "colorbalance=rs=-.06:bs=.08:rm=-.05:bm=.06",
    "Cinema": "eq=contrast=1.12:saturation=1.1:gamma=0.97,colorbalance=rs=-.04:bs=.05:rh=.05:bh=-.04",
    "Vívido": "eq=saturation=1.5:contrast=1.08",
    "Suave": "eq=brightness=0.04:contrast=0.92:saturation=0.9",
    "Vintage": "curves=preset=vintage",
    "Preto e branco": "hue=s=0,eq=contrast=1.1",
}


FADE = 0.5   # fade out de vídeo e áudio no fim de cada Short


def fim_limpo(ini, fim, words, total=None, mx=None):
    """Fim do Short numa hora certa: nunca no meio de uma palavra e, de preferência, no fim de uma frase.
    Procura o fim de frase mais próximo (até 3 s depois ou 6 s antes) e deixa uma folga curta de silêncio
    para o fade out não pegar a fala. Com mx (duração pedida), usa o tempo que sobra: busca o fim de frase mais
    perto de ini+mx, para o Short sair com a duração pedida e não bem menor. Sem palavras, só respeita o vídeo."""
    teto = total if total else fim + 8
    dur = fim - ini
    ref = ini + mx if mx and mx > dur + 1 else fim   # onde o fim "ideal" deveria cair
    ws = [w for w in words if ini <= w["start"] < max(fim, ref) + 8]
    if not [w for w in ws if w["start"] < fim]:
        return min(fim, teto)
    ends = (".", "?", "!", "…")
    frases = [w["end"] for w in ws if w["w"].rstrip("\"')»”").endswith(ends)]
    limite = (mx if mx else dur) + 0.5   # não estoura o tamanho pedido para chegar ao fim da frase
    cand = []
    for antes, depois, minimo in ((6, 3, 0.8), (14, 8, 0.6)):   # amplia a busca se não achar fim de frase
        cand = [e for e in frases if ref - antes <= e <= ref + depois and dur * minimo <= e - ini <= limite]
        if cand:
            break
    if not cand:   # sem fim de frase: usa uma pausa natural (vírgula ou silêncio entre palavras)
        pausas = [w["end"] for w, nx in zip(ws, ws[1:])
                  if nx["start"] - w["end"] >= 0.35 or w["w"].endswith((",", ";", ":"))]
        pausas += [ws[-1]["end"]] if ws else []
        cand = [e for e in pausas if ref - 6 <= e <= ref + 4 and dur * 0.8 <= e - ini <= limite]
    if cand:
        alvo = min(cand, key=lambda e: abs(e - ref))
    else:   # sem fim de frase por perto: ao menos termina a palavra em andamento
        corte = [w for w in ws if w["start"] < fim <= w["end"]]
        alvo = corte[0]["end"] if corte else max(w["end"] for w in ws if w["start"] < fim)
        alvo = max(alvo, fim - 0.0) if corte else min(alvo, fim)
    prox = min((w["start"] for w in words if w["start"] >= alvo), default=None)
    folga = 0.5 if prox is None else max(0.0, min(0.5, prox - alvo - 0.03))
    fim_final = alvo + folga
    for w in ws:   # tempos de palavras podem se sobrepor: nunca corta uma palavra ao meio
        if w["start"] < fim_final < w["end"]:
            fim_final = w["end"] + 0.1
    return min(fim_final, teto)


def renderizar(video, c, words, destino, modo, musica=None, legendas=None, sync=0.0, ajustes=None, mx=None):
    """ajustes: {'vol_voz': dB, 'vol_musica': dB, 'filtro': nome de FILTROS}."""
    aj = ajustes or {}
    vol_voz = max(-20.0, min(20.0, float(aj.get("vol_voz", 0))))
    vol_mus = max(-20.0, min(20.0, float(aj.get("vol_musica", 0))))
    filtro = FILTROS.get(aj.get("filtro") or "", "")
    ini = c["inicio"]
    fim = fim_limpo(ini, c["fim"], words, duracao(video), mx)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        faixa = tmp / "faixa.png"
        faixa_comentario(c["comentario"], faixa)
        grupos = grupos_editados(legendas) if legendas is not None else grupos_de_palavras(words, ini, fim, video, sync)
        lista = trilha_legendas(grupos, ini, fim, tmp)
        sw, sh = dimensoes(video)
        cadeia, topo = cadeia_base(modo, sw, sh, filtro)
        cadeia += (f";[{topo}][1:v]overlay=0:{band_y(modo, sw, sh, faixa)}[v1]"
                   f";[2:v]fps=30,format=rgba[leg];[v1][leg]overlay=0:{SUB_Y}:shortest=1[v2]"
                   f";[v2]fade=t=out:st={max(fim - ini - FADE, 0):.3f}:d={FADE}[v]")
        parcial = tmp / "saida.mp4"   # só substitui o Short anterior se terminar; parar não o estraga
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{ini:.3f}", "-t", f"{fim - ini:.3f}",
               "-i", str(video), "-i", str(faixa),
               "-f", "concat", "-safe", "0", "-i", str(lista)]
        if musica:
            dur = fim - ini
            cmd += ["-stream_loop", "-1", "-i", str(musica)]
            # voz inteira; música baixa, que abaixa mais ainda quando há fala; entra e sai suave
            cadeia += (f";[0:a]loudnorm=I=-16:TP=-1.5:LRA=11,volume={vol_voz}dB,asplit=2[voz][sc];"
                       f"[3:a]loudnorm=I={min(-6.0, -27 + vol_mus)}:TP=-3:LRA=7,afade=t=in:d=1,"
                       f"afade=t=out:st={max(dur - 1.5, 0):.2f}:d=1.5[m];"
                       f"[m][sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck];"
                       f"[voz][duck]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a0]")
        else:
            cadeia += f";[0:a]volume={vol_voz}dB,alimiter=limit=0.95[a0]"
        cadeia += f";[a0]afade=t=out:st={max(fim - ini - FADE, 0):.3f}:d={FADE}[a]"
        cmd += ["-filter_complex", cadeia, "-map", "[v]", "-map", "[a]",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
               "-r", "30", "-c:a", "aac", "-b:a", "160k", "-t", f"{fim - ini:.3f}",
               "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", str(parcial)]
        total_us = (fim - ini) * 1e6
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        ultimo = -1
        try:
            for linha in proc.stdout:
                if linha.startswith("out_time_us="):
                    try:
                        pct = min(99, int(int(linha.split("=")[1]) / total_us * 100))
                    except ValueError:
                        continue
                    if pct != ultimo:
                        ultimo = pct
                        print(f"\r  render {pct}%", end="", flush=True)
            erro = proc.stderr.read()
            if proc.wait() != 0:
                raise RuntimeError(f"ffmpeg falhou: {erro[-500:]}")
        finally:
            if proc.poll() is None:   # interrompido: não deixa o ffmpeg rodando solto
                proc.kill()
        shutil.move(str(parcial), str(destino))
        print("\r  render 100%", flush=True)


def previa(video, c, words, destino, modo, ajustes=None):
    """PNG 1080x1920 de como o Short fica: quadro do vídeo com o filtro, faixa de comentário e uma legenda."""
    aj = ajustes or {}
    filtro = FILTROS.get(aj.get("filtro") or "", "")
    ini, fim = c["inicio"], c["fim"]
    grupos = agrupar_palavras([w for w in words if ini <= w["start"] < fim])
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        faixa, leg = tmp / "faixa.png", tmp / "leg.png"
        faixa_comentario(c["comentario"], faixa)
        g = grupos[len(grupos) // 3] if grupos else [{"w": "LEGENDA", "start": 0, "end": 1}]
        img_legenda(g, min(1, len(g) - 1), leg)
        sw, sh = dimensoes(video)
        cadeia, topo = cadeia_base(modo, sw, sh, filtro)
        cadeia += f";[{topo}][1:v]overlay=0:{band_y(modo, sw, sh, faixa)}[v1];[v1][2:v]overlay=0:{SUB_Y}[v]"
        t = ini + (fim - ini) / 3
        run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video), "-i", str(faixa), "-i", str(leg),
             "-filter_complex", cadeia, "-map", "[v]", "-frames:v", "1", str(destino)])


def melhor_quadro(video, ini, fim):
    """Instante do trecho com o quadro mais nítido e bem iluminado (para a thumbnail). Ignora as pontas."""
    a, b = ini + min(3.0, (fim - ini) * 0.1), fim - min(3.0, (fim - ini) * 0.1)
    w, h = 160, 90
    raw = run(["ffmpeg", "-loglevel", "error", "-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", str(video), "-an",
               "-vf", f"fps=1,scale={w}:{h}", "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    n = len(raw) // (w * h)
    if n == 0:
        return (ini + fim) / 2
    quadros = np.frombuffer(raw[: n * w * h], dtype=np.uint8).reshape(n, h, w).astype(np.float32)
    melhor, pont = 0, -1.0
    for k, q in enumerate(quadros):
        nitidez = float(np.abs(np.diff(q, axis=1)).mean() + np.abs(np.diff(q, axis=0)).mean())
        luz = float(q.mean())
        penal = 0.3 if (luz < 35 or luz > 220) else 1.0   # escuro ou estourado demais
        if nitidez * penal > pont:
            melhor, pont = k, nitidez * penal
    return a + melhor + 0.5


def thumbnails(video, c, pasta, i, modo, ajustes=None):
    """Gera thumb_NN.jpg (1280x720, para o YouTube) e capa_NN.jpg (1080x1920, vertical) do Short."""
    aj = ajustes or {}
    filtro = FILTROS.get(aj.get("filtro") or "", "")
    t = melhor_quadro(video, c["inicio"], c["fim"])
    texto = (sem_emoji(c.get("comentario", "")) or "").strip().upper() or "ASSISTA ATÉ O FIM"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        quadro = tmp / "q.png"
        vf = ["scale=1280:720:force_original_aspect_ratio=increase", "crop=1280:720"]
        if filtro:
            vf.append(filtro)
        run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
             "-vf", ",".join(vf), str(quadro)])
        im = Image.open(quadro).convert("RGBA")
        # degradê escuro embaixo para o texto ler bem
        grad = Image.new("RGBA", im.size, (0, 0, 0, 0))
        gd = ImageDraw.Draw(grad)
        for y in range(im.height // 3, im.height):
            gd.line([(0, y), (im.width, y)], fill=(0, 0, 0, int(215 * (y - im.height / 3) / (im.height * 2 / 3))))
        im = Image.alpha_composite(im, grad)
        d = ImageDraw.Draw(im)
        tam = 120
        while True:   # maior fonte que cabe em até 2 linhas
            f = fonte(tam)
            linhas = quebrar(texto, f, im.width - 120)
            if len(linhas) <= 2 or tam <= 54:
                break
            tam -= 6
        lh = int(tam * 1.12)
        y = im.height - 50 - lh * len(linhas)
        for k, l in enumerate(linhas):
            cor = (255, 221, 0, 255) if k == len(linhas) - 1 and len(linhas) > 1 else (255, 255, 255, 255)
            larg = d.textlength(l, font=f)
            d.text(((im.width - larg) / 2, y + k * lh), l, font=f, fill=cor,
                   stroke_width=max(5, tam // 12), stroke_fill=(0, 0, 0, 255))
        im.convert("RGB").save(pasta / f"thumb_{i:02d}.jpg", quality=92)
        # capa vertical: o mesmo enquadramento do Short (faixa com o comentário + vídeo), sem legenda
        faixa = tmp / "faixa.png"
        faixa_comentario(c.get("comentario", ""), faixa)
        sw, sh = dimensoes(video)
        cadeia, topo = cadeia_base(modo, sw, sh, filtro)
        cadeia += f";[{topo}][1:v]overlay=0:{band_y(modo, sw, sh, faixa)}[v]"
        run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video), "-i", str(faixa),
             "-filter_complex", cadeia, "-map", "[v]", "-frames:v", "1", "-q:v", "2", str(pasta / f"capa_{i:02d}.jpg")])


# ------------------------------------------------------------------- principal
def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # "Parar" limpa os temporários
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("video", nargs="?")
    ap.add_argument("--qtd", type=int, default=5, help="quantidade de Shorts")
    ap.add_argument("--min", type=int, default=60, dest="mn", help="duração mínima (s)")
    ap.add_argument("--max", type=int, default=60, dest="mx", help="duração máxima (s)")
    ap.add_argument("--modelo-whisper", default="medium", help="tiny/base/small/medium/large-v3")
    ap.add_argument("--modo", choices=["fundo", "preencher"], default="fundo",
                    help="fundo: vídeo inteiro sobre fundo desfocado; preencher: corta o centro")
    ap.add_argument("--saida", help="pasta de saída (padrão: shorts_<nome do vídeo>)")
    ap.add_argument("--nomes", default="", help="nomes próprios extras: 'Nome, outro, errado=certo'")
    ap.add_argument("--modelo-ia", default="qwen2.5:7b", help="modelo do Ollama (ex.: qwen2.5:14b)")
    ap.add_argument("--musica", default="auto", help="auto (pasta musicas/), nenhuma ou nome de um arquivo da pasta")
    ap.add_argument("--sem-abrir", action="store_true", help="não abre a pasta no Finder ao terminar")
    a = ap.parse_args()
    global MODELO_IA
    MODELO_IA = a.modelo_ia

    video = Path(a.video).expanduser().resolve() if a.video else escolher_video()
    if not video.exists():
        sys.exit(f"Arquivo não encontrado: {video}")
    saida = Path(a.saida) if a.saida else Path(__file__).parent / "saida" / f"shorts_{video.stem}"
    saida.mkdir(parents=True, exist_ok=True)
    (saida / "meta.json").write_text(json.dumps({"video": str(video), "modo": a.modo, "musica": a.musica, "mx": a.mx}))
    total = duracao(video)
    print(f"Vídeo: {video.name} ({mmss(total)})")

    (saida / "nomes.txt").write_text(a.nomes.replace(",", "\n"))
    glos = Glossario.carregar(a.nomes)
    print(f"• Nomes próprios: {glos.lista() or 'nenhum'}")
    segs = corrigir_segs(transcrever(video, a.modelo_whisper, saida / "transcricao.json", glos), glos)
    if not segs:
        sys.exit("Whisper não encontrou fala no vídeo.")
    cortes = detectar_cenas(video, saida / "cenas.json")
    energia = energia_por_segundo(video, saida / "energia.npy")
    escolhidos = selecionar(segs, cortes, a.qtd, a.mn, a.mx, total, glos, energia)
    (saida / "selecao.json").write_text(json.dumps(escolhidos, ensure_ascii=False, indent=2))
    words = [w for s in segs for w in s["words"]]

    if a.musica != "nenhuma" and not faixas_musica():
        print("  (sem músicas em musicas/: os Shorts saem só com o áudio original)")
    for i, c in enumerate(escolhidos, 1):
        nome = saida / f"short_{i:02d}.mp4"
        print(f"• Short {i}/{len(escolhidos)}  {mmss(c['inicio'])}–{mmss(c['fim'])}  "
              f"{c['comentario']}")
        if c["fim"] - c["inicio"] > 60:
            print("  AVISO: passa de 60 s; o YouTube só trata como Short até o limite da sua conta.")
        renderizar(video, c, words, nome, a.modo, escolher_musica(a.musica, i), mx=a.mx)
        nome.with_suffix(".txt").write_text(metadados(c, segs, glos, nome_filme(video.stem), nome))
    print(f"\nPronto! {len(escolhidos)} Shorts em: {saida}")
    if not a.sem_abrir:
        subprocess.run(["open", str(saida)])


if __name__ == "__main__":
    main()

