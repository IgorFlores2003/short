import { Component, ElementRef, computed, effect, inject, input, output, signal, untracked, viewChild } from '@angular/core';
import { ApiService, Corte, Legenda } from './api.service';

@Component({
  selector: 'app-short',
  host: { class: 'short' },
  styles: `.nota { font-size:12px; color:var(--mut); line-height:1.4; }
    summary { cursor:pointer; font-size:13px; color:var(--mut); }
    details pre { margin:8px 0; max-height:none; }
    .legs { max-height:320px; overflow:auto; margin:8px 0; display:flex; flex-direction:column; gap:8px; }
    .leg { display:flex; flex-direction:column; gap:6px; padding:8px; border:1px solid var(--line); border-radius:8px; }
    .leg .txt { display:flex; gap:6px; align-items:center; }
    .leg input.t { flex:1; min-width:0; padding:6px 8px; font-size:14px; }
    .leg .tempos { display:flex; flex-direction:column; gap:6px; font-size:12px; color:var(--mut); }
    .step { display:grid; grid-template-columns:58px 34px 1fr 34px; align-items:center; gap:6px; }
    .step button { width:100%; }
    .step button { padding:2px 9px; font-size:15px; line-height:1.2; background:var(--sec); color:var(--txt); border-color:var(--line); font-weight:500; }
    .step output { white-space:nowrap; text-align:center; font-size:13px; color:var(--txt); font-variant-numeric:tabular-nums; }
    .play { padding:4px 9px; font-size:13px; background:var(--sec); color:var(--txt); border-color:var(--line); font-weight:500; }
    .desloca { display:grid; grid-template-columns:1fr 1fr; gap:6px; margin:6px 0; font-size:12px; color:var(--mut); }
    .desloca span { grid-column:1 / -1; }
    .desloca button { padding:6px 9px; font-size:13px; }
    .pv { position:relative; width:200px; aspect-ratio:9/16; background:#000; border-radius:8px; overflow:hidden; margin:8px auto; --w:200px; }
    .pv video { position:absolute; inset:0; width:100%; height:100%; object-fit:contain; }
    .pv .cap { position:absolute; left:4%; right:4%; top:74%; text-align:center; line-height:1.1; color:#fff; font-size:calc(var(--w) * 0.072);
      -webkit-text-stroke:calc(var(--w) * 0.014) #000; paint-order:stroke fill; pointer-events:none; }
    .pv .cap .at { color:#ffdd00; }
    .pvctl { display:flex; gap:8px; align-items:center; margin-bottom:6px; }
    .pvctl input { flex:1; min-width:0; }
    .th { width:100%; border-radius:6px; margin:8px 0; border:1px solid var(--line); }
    .bt { padding:6px 10px; font-size:13px; border:1px solid var(--line); border-radius:4px; background:var(--sec); color:var(--txt); text-decoration:none; font-weight:500; }
    .acoes { display:flex; gap:6px; flex-wrap:wrap; margin-top:6px; }
    .acoes button { padding:6px 10px; font-size:13px; }`,
  template: `
    @if (short().arquivo) {
      <video #vid controls preload="metadata" [src]="url()"></video>
    } @else {
      <div class="vazio">Sem arquivo</div>
    }
    <div class="t"><b>Short {{ short().i }}</b><span>{{ mm(short().inicio) }}–{{ mm(short().fim) }} do original</span></div>
    <textarea [value]="rascunho()" (input)="rascunho.set(valor($event))"></textarea>
    <button type="button" class="sec" [disabled]="ocupado()" (click)="renderizar.emit(item())">Renderizar de novo</button>
    <button type="button" class="sec" [disabled]="ocupado()" (click)="excluir.emit(short().i)">Excluir</button>
    <details (toggle)="abrirLegendas($event)">
      <summary>Editar legendas</summary>
      @if (carregando()) { <div class="nota">Carregando…</div> }
      @if (erroLeg()) { <div class="nota">Não foi possível carregar as legendas.</div> }
      @if (legendas(); as lista) {
        <div class="pv">
          <video #pv [src]="origem()" preload="auto" playsinline
            (loadedmetadata)="posPv(0)" (play)="rodando.set(true); laco()" (pause)="rodando.set(false)" (seeked)="atualizarT()"></video>
          <div class="cap" [style.font-family]="familia()">
            @for (p of palavrasAtuais(); track $index) { <span [class.at]="p.at">{{ p.w }} </span> }
          </div>
        </div>
        <div class="pvctl">
          <button type="button" class="sec play" (click)="tocar()">{{ rodando() ? '❚❚' : '▶' }}</button>
          <input type="range" min="0" [max]="corte().duracao" step="0.05" [value]="tPv()" (input)="posPv(+valor($event))" aria-label="Posição da prévia">
          <span class="nota">{{ seg(tPv()) }}</span>
        </div>
        <div class="nota">Prévia sem renderizar: as legendas aparecem aqui como estão na lista. Mudou um tempo? Já vale.</div>
        <div class="desloca">
          <span>Todas as legendas:</span>
          <button type="button" class="sec" (click)="deslocar(-0.1)">◀ Mais cedo</button>
          <button type="button" class="sec" (click)="deslocar(0.1)">Mais tarde ▶</button>
        </div>
        <div class="legs">
          @for (g of lista; track $index) {
            <div class="leg">
              <div class="txt">
                <button type="button" class="play" (click)="ir(g.ini)" title="Ver este trecho">▶</button>
                <input class="t" [value]="g.texto" maxlength="40" (input)="mudar($index, valor($event))" aria-label="Texto da legenda">
              </div>
              <div class="tempos">
                <span class="step"><span>Aparece</span>
                  <button type="button" (click)="ajustar($index, 'ini', -0.1)" aria-label="Aparecer mais cedo">−</button>
                  <output>{{ seg(g.ini) }}</output>
                  <button type="button" (click)="ajustar($index, 'ini', 0.1)" aria-label="Aparecer mais tarde">+</button>
                </span>
                <span class="step"><span>Some</span>
                  <button type="button" (click)="ajustar($index, 'fim', -0.1)" aria-label="Sumir mais cedo">−</button>
                  <output>{{ seg(g.fim) }}</output>
                  <button type="button" (click)="ajustar($index, 'fim', 0.1)" aria-label="Sumir mais tarde">+</button>
                </span>
              </div>
            </div>
          }
        </div>
        <div class="nota">Cada − / + muda 0,1 s e mostra o trecho. Apague o texto para remover a legenda.</div>
        <div class="acoes">
          <button type="button" [disabled]="ocupado()" (click)="salvarLegendas()">Salvar legendas e renderizar</button>
          @if (editado()) { <button type="button" class="sec" [disabled]="ocupado()" (click)="restaurar()">Voltar ao original</button> }
        </div>
      }
    </details>
    <details>
      <summary>Thumbnail</summary>
      @if (short().thumb) {
        <img class="th" [src]="'/media/' + pasta() + '/' + short().thumb + '?v=' + short().tv" alt="Thumbnail do Short">
        <div class="acoes">
          <a class="bt" [href]="'/media/' + pasta() + '/' + short().thumb + '?v=' + short().tv" [download]="'thumb_' + short().i + '.jpg'">Baixar thumb 16:9</a>
          <a class="bt" [href]="'/media/' + pasta() + '/' + short().capa + '?v=' + short().tv" [download]="'capa_' + short().i + '.jpg'">Baixar capa vertical</a>
        </div>
      }
      <div class="nota">O quadro mais nítido do Short com o comentário em letras grandes. Usa a fonte e o filtro do projeto.</div>
      @if (erroThumb()) { <div class="nota">{{ erroThumb() }}</div> }
      <button type="button" class="sec" [disabled]="gerandoThumb()" (click)="gerarThumb()">{{ gerandoThumb() ? 'Gerando…' : (short().thumb ? 'Gerar de novo' : 'Gerar thumbnail') }}</button>
    </details>
    @if (short().texto) {
      <details>
        <summary>Texto para postar</summary>
        <pre>{{ short().texto }}</pre>
        <button type="button" class="sec" (click)="copiar()">{{ copiado() ? 'Copiado' : 'Copiar texto' }}</button>
      </details>
    }
  `,
})
export class ShortCard {
  short = input.required<Corte>();
  pasta = input.required<string>();
  ocupado = input(false);
  fonte = input('Arial Black');
  renderizar = output<{ i: number; comentario: string }>();
  excluir = output<number>();

  private api = inject(ApiService);
  private vid = viewChild<ElementRef<HTMLVideoElement>>('vid');
  private pv = viewChild<ElementRef<HTMLVideoElement>>('pv');
  corte = signal({ inicio: 0, duracao: 60 });
  tPv = signal(0);
  rodando = signal(false);
  familia = signal('Arial Black, Impact, sans-serif');
  origem = computed(() => `/api/original?pasta=${encodeURIComponent(this.pasta())}`);
  palavrasAtuais = computed(() => {
    const t = this.tPv();
    const g = (this.legendas() ?? []).find((x) => x.texto.trim() && t >= x.ini && t < Math.max(x.fim, x.ini + 0.3) + 0.15);
    if (!g) return [];
    const pal = g.texto.trim().toUpperCase().split(/\s+/);
    const passo = (Math.max(g.fim, g.ini + 0.3) - g.ini) / pal.length;
    const at = Math.min(pal.length - 1, Math.max(0, Math.floor((t - g.ini) / passo)));
    return pal.map((w, i) => ({ w, at: i === at }));
  });
  legendas = signal<Legenda[] | null>(null);
  editado = signal(false);
  carregando = signal(false);
  erroLeg = signal(false);
  rascunho = signal('');
  copiado = signal(false);
  gerandoThumb = signal(false);
  erroThumb = signal('');
  gerarThumb() {
    this.gerandoThumb.set(true);
    this.erroThumb.set('');
    this.api.thumb(this.pasta(), this.short().i).subscribe({
      next: () => { this.gerandoThumb.set(false); this.api.atualizar(); },
      error: (e) => { this.gerandoThumb.set(false); this.erroThumb.set(e.error?.erro ?? 'Não foi possível gerar.'); },
    });
  }
  private ultimoServidor: string | undefined;
  url = computed(() => `/media/${encodeURIComponent(this.pasta())}/${this.short().arquivo}?v=${this.short().v}#t=0.1`);
  item = () => ({ i: this.short().i, comentario: this.rascunho() });

  constructor() {
    // carrega a fonte escolhida no projeto para a prévia das legendas
    effect(() => {
      const nome = this.fonte();
      const ff = new FontFace('prev-' + nome, `url(/api/fonte-arquivo?nome=${encodeURIComponent(nome)})`);
      ff.load().then((f) => { document.fonts.add(f); this.familia.set(`'prev-${nome}', sans-serif`); }, () => {});
    });
    // só sobrescreve o que o usuário digitou quando o servidor trouxer um comentário diferente
    effect(() => {
      const c = this.short().comentario;
      untracked(() => {
        if (c !== this.ultimoServidor) { this.ultimoServidor = c; this.rascunho.set(c); }
      });
    });
  }

  copiar() {
    navigator.clipboard.writeText(this.short().texto ?? '').then(() => {
      this.copiado.set(true);
      setTimeout(() => this.copiado.set(false), 1500);
    });
  }

  abrirLegendas(e: Event) {
    if (!(e.target as HTMLDetailsElement).open || this.legendas() || this.carregando()) return;
    this.carregar();
  }

  private carregar() {
    this.carregando.set(true);
    this.erroLeg.set(false);
    this.api.legendas(this.pasta(), this.short().i).subscribe({
      next: (r) => { this.legendas.set(r.grupos); this.editado.set(r.editado); this.corte.set({ inicio: r.inicio, duracao: r.duracao }); this.carregando.set(false); },
      error: () => { this.erroLeg.set(true); this.carregando.set(false); },
    });
  }

  ajustar(i: number, campo: 'ini' | 'fim', d: number) {
    const g = this.legendas()![i];
    const n = Math.max(0, +(g[campo] + d).toFixed(2));
    this.legendas.update((l) => l!.map((x, k) => (k === i ? { ...x, [campo]: n } : x)));
    this.ir(campo === 'ini' ? n : Math.max(0, n - 1));
  }

  deslocar(d: number) {
    this.legendas.update((l) => l!.map((g) => ({ ...g, ini: Math.max(0, +(g.ini + d).toFixed(2)), fim: Math.max(0, +(g.fim + d).toFixed(2)) })));
  }

  mudar(i: number, texto: string) {
    this.legendas.update((l) => l!.map((g, k) => (k === i ? { ...g, texto } : g)));
  }

  posPv(t: number) {
    const v = this.pv()?.nativeElement;
    if (!v) return;
    v.currentTime = this.corte().inicio + Math.max(0, Math.min(t, this.corte().duracao));
    this.tPv.set(t);
  }

  atualizarT() {
    const v = this.pv()?.nativeElement;
    if (v) this.tPv.set(Math.max(0, v.currentTime - this.corte().inicio));
  }

  tocar() {
    const v = this.pv()?.nativeElement;
    if (!v) return;
    if (!v.paused) { v.pause(); return; }
    if (this.tPv() >= this.corte().duracao - 0.05) this.posPv(0);
    v.play();
  }

  laco() {
    const v = this.pv()?.nativeElement;
    if (!v || v.paused) return;
    this.atualizarT();
    if (this.tPv() >= this.corte().duracao) { v.pause(); return; }
    requestAnimationFrame(() => this.laco());
  }

  ir(t: number) {
    if (this.pv()) {
      this.posPv(Math.max(0, t - 0.4));
      this.pv()!.nativeElement.play();
      return;
    }
    const v = this.vid()?.nativeElement;
    if (v) { v.currentTime = t; v.play(); }
  }

  salvarLegendas() {
    this.api.salvarLegendas(this.pasta(), this.short().i, this.legendas()!).subscribe(() => {
      this.editado.set(true);
      this.renderizar.emit(this.item());
    });
  }

  restaurar() {
    this.api.restaurarLegendas(this.pasta(), this.short().i).subscribe(() => {
      this.legendas.set(null);
      this.carregar();
      this.renderizar.emit(this.item());
    });
  }

  seg(t: number) { return t.toFixed(1).replace('.', ',') + ' s'; }

  valor(e: Event) { return (e.target as HTMLInputElement | HTMLTextAreaElement).value; }
  mm(t: number) { return `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`; }
}
