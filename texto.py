"""Refaz o texto de postagem (título, descrição, onde assistir, direitos autorais, hashtags) dos Shorts.
Uso: python texto.py saida/<pasta> [1,3]   (sem lista = todos)
Usa os dados já escritos pela IA (short_NN.json); só chama a IA para Shorts que ainda não têm."""
import json, signal, sys
from pathlib import Path
import gerador as g

signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
pasta = Path(sys.argv[1])
quais = {int(x) for x in sys.argv[2].split(",") if x} if len(sys.argv) > 2 and sys.argv[2] else None
meta = json.loads((pasta / "meta.json").read_text())
filme = meta.get("filme") or g.nome_filme(Path(meta["video"]).stem)
onde = meta.get("onde", "")
extra = (pasta / "nomes.txt").read_text() if (pasta / "nomes.txt").exists() else ""
glos = g.Glossario.carregar(extra)
segs = g.corrigir_segs(json.loads((pasta / "transcricao.json").read_text()), glos)
itens = json.loads((pasta / "selecao.json").read_text())
fila = [(i, c) for i, c in enumerate(itens, 1) if not c.get("excluido") and (not quais or i in quais)]
for k, (i, c) in enumerate(fila, 1):
    print(f"• Texto {k}/{len(fila)}  (Short {i})", flush=True)
    arq = pasta / f"short_{i:02d}.json"
    if arq.exists():
        dados = json.loads(arq.read_text())
    else:
        dados = g.dados_postagem(c, segs, glos, filme)
        arq.write_text(json.dumps(dados, ensure_ascii=False, indent=1))
    (pasta / f"short_{i:02d}.txt").write_text(g.compor_postagem(dados, filme, onde))
print("Pronto!", flush=True)
