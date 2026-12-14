"""Cria um Short de uma cena pedida em texto (ex.: "quando o Harry conhece o Rony").
Uso: python pedido.py saida/<pasta> "descrição da cena" [min] [max]
Procura a cena na transcrição com a IA local, ajusta o corte e adiciona o Short ao projeto."""
import json, signal, sys
from pathlib import Path
import gerador as g

signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
pasta = Path(sys.argv[1])
pedido = sys.argv[2].strip()
mn = int(sys.argv[3]) if len(sys.argv) > 3 else 60
mx = int(sys.argv[4]) if len(sys.argv) > 4 else 60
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


# 1) varre o vídeo em janelas e pergunta à IA o quanto cada uma mostra a cena pedida
TAM, PASSO = 240, 180
inicios = list(range(0, int(total), PASSO)) or [0]
print("• IA local procurando a cena pedida...", flush=True)
pont = []
for k, t0 in enumerate(inicios, 1):
    ss = [s for s in segs if t0 <= s["start"] < t0 + TAM]
    print(f"janela {k}/{len(inicios)}", flush=True)
    if not ss:
        continue
    r = g.ollama_json(f"""Vídeo: "{titulo}". O usuário quer um Short desta cena: "{pedido}".
Abaixo, a transcrição de um trecho (tempo em segundos entre colchetes). Esse trecho mostra a cena pedida acontecendo?
Dê "nota" de 0 a 10: 0 = nada a ver; 5 = fala do assunto, mas a cena não está aqui; 9-10 = é exatamente essa cena.
Responda APENAS JSON: {{"nota":0}}

TRANSCRIÇÃO:
{linhas(ss)}""")
    pont.append((nota(r, "nota"), t0))

pont.sort(reverse=True)
if not pont or pont[0][0] < 4:
    sys.exit("Não encontrei essa cena. Descreva com falas, nomes ou o que acontece nela e tente de novo.")

# 2) refina nas melhores janelas: início e fim exatos da cena
achados = []
for n0, t0 in pont[:2]:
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
             float(meta.get("sync", 0)), {k: meta.get(k) for k in ("vol_voz", "vol_musica", "filtro") if meta.get(k) is not None})
destino.with_suffix(".txt").write_text(g.metadados(c, segs, glos, titulo))
print("Pronto!", flush=True)
