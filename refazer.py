"""Renderiza de novo Shorts a partir de selecao.json.
Uso: python refazer.py saida/<pasta> [1,3,5]   (sem lista = todos)"""
import json, signal, sys
from pathlib import Path
import gerador as g

signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
pasta = Path(sys.argv[1])
meta = json.loads((pasta / "meta.json").read_text())
quais = {int(x) for x in sys.argv[2].split(",")} if len(sys.argv) > 2 and sys.argv[2] else None
g.definir_fonte(meta.get("fonte"))
extra = (pasta / "nomes.txt").read_text() if (pasta / "nomes.txt").exists() else ""
glos = g.Glossario.carregar(extra)
segs = g.corrigir_segs(json.loads((pasta / "transcricao.json").read_text()), glos)
words = [w for s in segs for w in s["words"]]
leg_arq = pasta / "legendas.json"
editadas = json.loads(leg_arq.read_text()) if leg_arq.exists() else {}
todos = json.loads((pasta / "selecao.json").read_text())
fila = [(i, c) for i, c in enumerate(todos, 1) if (not quais or i in quais) and not c.get("excluido")]
for k, (i, c) in enumerate(fila, 1):
    c["comentario"] = g.sem_emoji(glos.corrigir_texto(c["comentario"])) or "Olha só isso"
    print(f"• Short {k}/{len(fila)}  (nº {i}): {c['comentario']}", flush=True)
    g.renderizar(Path(meta["video"]), c, words, pasta / f"short_{i:02d}.mp4", meta.get("modo", "fundo"), g.escolher_musica(meta.get("musica", "auto"), i),
                 editadas.get(str(i)), float(meta.get("sync", 0)),
                 {k: meta.get(k) for k in ("vol_voz", "vol_musica", "filtro") if meta.get(k) is not None}, meta.get("mx"))
print("Pronto!", flush=True)
