"""Cria um Short de uma cena pedida em texto (ex.: "quando o Harry conhece o Rony").
Uso: python pedido.py saida/<pasta> "descrição da cena" [min] [max]
Procura a cena na transcrição com a IA local, ajusta o corte e adiciona o Short ao projeto."""
import json, re, signal, sys
from pathlib import Path
import gerador as g

signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
pasta = Path(sys.argv[1])
pedido = sys.argv[2].strip()
mn = int(sys.argv[3]) if len(sys.argv) > 3 else 60
mx = int(sys.argv[4]) if len(sys.argv) > 4 else 60
manual = float(sys.argv[5]) if len(sys.argv) > 5 and sys.argv[5] else None   # início informado pelo usuário (s)
meta = json.loads((pasta / "meta.json").read_text())
video = Path(meta["video"])
titulo = video.stem.replace("_", " ")
extra = (pasta / "nomes.txt").read_text() if (pasta / "nomes.txt").exists() else ""
glos = g.Glossario.carregar(extra)
segs = g.corrigir_segs(json.loads((pasta / "transcricao.json").read_text()), glos)
cortes = json.loads((pasta / "cenas.json").read_text()) if (pasta / "cenas.json").exists() else []
total = g.duracao(video)
if not segs:
    sys.exit("Este projeto não tem transcrição.")


def linhas(ss, base=0.0):
    return "\n".join(f"[{s['start'] - base:.0f}] {s['text']}" for s in ss)


def nota(d, k, padrao=0.0):
    try:
        return max(0.0, min(10.0, float(d.get(k, padrao))))
    except (AttributeError, TypeError, ValueError):
        return padrao


if manual is not None:
    # início informado: não depende de fala (cenas de ação quase não têm diálogo na transcrição)
    c = {"inicio": max(0.0, min(manual, total - 5)), "comentario": ""}
    c["fim"] = min(c["inicio"] + mx, total)
    c["nota"] = 10.0
    c["pedido"] = pedido
    c["motivo"] = f"Cena pedida: {pedido}"[:160]
    print(f"  usando o início informado: {g.mmss(c['inicio'])}", flush=True)
    falas = " ".join(sg["text"] for sg in segs if c["inicio"] <= sg["start"] < c["fim"])
    if falas.strip():
        g.comentar(c, segs, glos)
    else:
        c["comentario"] = (pedido[:1].upper() + pedido[1:])[:60]
else:
    # 1a) palavras-chave: as do pedido (peso 2) + as que a IA espera ouvir nessa cena do filme (peso 1)
    PARADAS = {"quando", "onde", "como", "cena", "parte", "momento", "video", "filme", "para", "porque", "essa", "esse",
               "aquela", "aquele", "uma", "dele", "dela", "seus", "suas", "com", "dos", "das", "que"}
    pesos = {}
    for t in re.findall(r"\w{4,}", g.norm(pedido)):
        if t not in PARADAS:
            pesos[t] = 2.0
    print("• IA local procurando a cena pedida...", flush=True)
    r = g.ollama_json(f"""Vídeo: "{titulo}". O usuário quer um Short desta cena: "{pedido}".
    Liste de 15 a 25 palavras ou falas curtas (português do Brasil, como numa legenda) que provavelmente são ditas
    nessa cena: nomes de personagens, objetos, lugares, feitiços e frases características. Só termos que aparecem
    na cena, nada genérico. Responda APENAS JSON: {{"palavras":["..."]}}""")
    for t in (r.get("palavras", []) if isinstance(r, dict) else []):
        for w in re.findall(r"\w{4,}", g.norm(str(t))):
            if w not in PARADAS:
                pesos.setdefault(w, 1.0)
    print(f"  buscando por: {', '.join(list(pesos)[:12])}", flush=True)

    # 1b) pontua janelas curtas pelas palavras-chave (rápido) e guarda as mais promissoras
    LEX, PASSO_L = 120, 40
    def pontos_lex(t0):
        achou = {}
        for sg in segs:
            if t0 <= sg["start"] < t0 + LEX:
                for w in re.findall(r"\w{4,}", g.norm(sg["text"])):
                    if w in pesos:
                        achou[w] = achou.get(w, 0) + 1
        return sum(pesos[w] * (1 + 0.3 * min(n - 1, 3)) for w, n in achou.items())

    lex = sorted(((pontos_lex(t0), t0) for t0 in range(0, int(total), PASSO_L)), reverse=True)
    tops = []
    for sc, t0 in lex:   # janelas distintas (a 200 s ou mais uma da outra)
        if sc > 0 and all(abs(t0 - o) >= 200 for _, o in tops):
            tops.append((sc, t0))
        if len(tops) == 6:
            break
    if not tops:   # nada casou: cai na varredura da IA em janelas largas
        tops = [(0.0, float(t0)) for t0 in range(0, int(total), 180)][:40]
    maxlex = max((sc for sc, _ in tops), default=1) or 1

    # 1c) a IA confere as candidatas (janela de 240 s em volta de cada uma)
    TAM = 240
    pont = []
    for k, (sc, t0) in enumerate(tops, 1):
        t0 = max(0.0, t0 - 60)
        ss = [sg for sg in segs if t0 <= sg["start"] < t0 + TAM]
        print(f"janela {k}/{len(tops)}", flush=True)
        if not ss:
            continue
        r = g.ollama_json(f"""Vídeo: "{titulo}". O usuário quer um Short desta cena: "{pedido}".
    Abaixo, a transcrição de um trecho (tempo em segundos entre colchetes). Esse trecho mostra a cena pedida acontecendo?
    Dê "nota" de 0 a 10: 0 = nada a ver; 5 = fala do assunto, mas a cena não está aqui; 9-10 = é exatamente essa cena.
    Responda APENAS JSON: {{"nota":0}}

    TRANSCRIÇÃO:
    {linhas(ss)}""")
        pont.append((nota(r, "nota") + 5 * sc / maxlex, t0))

    pont.sort(reverse=True)
    if not pont or pont[0][0] < 3:
        sys.exit("Não encontrei essa cena. Descreva com falas, nomes ou o que acontece nela e tente de novo.")

    # 2) refina nas melhores janelas: início e fim exatos da cena
    achados = []
    for n0, t0 in pont[:2]:
        n0 = min(10.0, n0 * 10 / 15)
        ss = [s for s in segs if t0 <= s["start"] < t0 + TAM]
        r = g.ollama_json(f"""Vídeo: "{titulo}". Cena pedida: "{pedido}".
    Transcrição (tempo em segundos entre colchetes):
    {linhas(ss)}

    Marque onde essa cena começa e termina. Ela deve ter entre {mn} e {mx} segundos, começar no início de uma fala
    e terminar quando a ideia fecha. Se a cena não está aqui, dê nota baixa.
    Responda APENAS JSON: {{"inicio":segundos,"fim":segundos,"nota":0-10}}""")
        try:
            c = {"inicio": float(r["inicio"]), "fim": float(r["fim"]), "nota": nota(r, "nota", n0), "comentario": ""}
        except (KeyError, TypeError, ValueError):
            c = {"inicio": float(t0), "fim": float(t0 + mx), "nota": n0 * 0.8, "comentario": ""}
        if c["fim"] <= c["inicio"]:
            c["fim"] = c["inicio"] + mx
        c["nota"] = (c["nota"] + n0) / 2
        achados.append(c)

    achados.sort(key=lambda c: -c["nota"])
    c = None
    for cand in achados:
        c = g.ajustar(cand, segs, cortes, mn, mx, total)
        if c:
            break
    if not c:
        c = {**achados[0], "fim": min(achados[0]["inicio"] + mx, total)}
    c["pedido"] = pedido
    c["motivo"] = f"Cena pedida: {pedido}"[:160]
    print(f"  achei em {g.mmss(c['inicio'])}–{g.mmss(c['fim'])} (nota {c['nota']:.1f})", flush=True)
    antes = max((sg["end"] for sg in segs if sg["end"] <= c["inicio"]), default=0.0)
    if c["inicio"] - antes > 45:
        print(f"  Obs.: há {c['inicio'] - antes:.0f} s sem fala logo antes ({g.mmss(antes)}–{g.mmss(c['inicio'])}); "
              f"se a cena pedida é uma ação, informe o minuto de início.", flush=True)
    g.comentar(c, segs, glos)


# 3) acrescenta ao projeto e renderiza
sel = pasta / "selecao.json"
todos = json.loads(sel.read_text())
todos.append(c)
i = len(todos)
sel.write_text(json.dumps(todos, ensure_ascii=False, indent=2))
words = [w for s in segs for w in s["words"]]
g.definir_fonte(meta.get("fonte"))
print(f"• Short 1/1  (nº {i}): {c['comentario']}", flush=True)
destino = pasta / f"short_{i:02d}.mp4"
g.renderizar(video, c, words, destino, meta.get("modo", "fundo"), g.escolher_musica(meta.get("musica", "auto"), i), None,
             float(meta.get("sync", 0)), {k: meta.get(k) for k in ("vol_voz", "vol_musica", "filtro") if meta.get(k) is not None}, mx)
destino.with_suffix(".txt").write_text(g.metadados(c, segs, glos, meta.get("filme") or g.nome_filme(video.stem), destino, meta.get("onde", "")))
print("Pronto!", flush=True)
