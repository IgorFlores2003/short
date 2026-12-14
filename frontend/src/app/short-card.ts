import { Component, ElementRef, computed, effect, inject, input, output, signal, untracked, viewChild } from '@angular/core';
import { ApiService, Corte, Legenda } from './api.service';

@Component({
  selector: 'app-short',
  host: { class: 'short' },
  styles: `.nota { font-size:12px; color:var(--mut); line-height:1.4; }
    summary { cursor:pointer; font-size:13px; color:var(--mut); }
    details pre { margin:8px 0; max-height:none; }
    .legs { max-height:240px; overflow:auto; margin:8px 0; display:flex; flex-direction:column; gap:4px; }
    .leg { display:flex; gap:6px; align-items:center; }
    .leg input { flex:1; min-width:0; padding:5px 8px; font-size:13px; }
    .tempo { padding:3px 6px; font-size:12px; font-variant-numeric:tabular-nums; background:var(--sec); color:var(--txt); border-color:var(--line); font-weight:500; }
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
    <button type="button" class="sec" [disabled]="ocupado()" (click)="confirmarExcluir()">Excluir</button>
    <details (toggle)="abrirLegendas($event)">
      <summary>Editar legendas</summary>
      @if (carregando()) { <div class="nota">Carregando…</div> }
      @if (erroLeg()) { <div class="nota">Não foi possível carregar as legendas.</div> }
      @if (legendas(); as lista) {
        <div class="legs">
          @for (g of lista; track $index) {
            <div class="leg">
              <button type="button" class="tempo" (click)="ir(g.ini)" [title]="'Ir para ' + g.ini + ' s'">{{ seg(g.ini) }}</button>
              <input [value]="g.texto" maxlength="40" (input)="mudar($index, valor($event))" aria-label="Texto da legenda">
            </div>
          }
        </div>
        <div class="nota">Apague o texto para remover uma legenda. Clique no tempo para ver o trecho.</div>
        <div class="acoes">
          <button type="button" [disabled]="ocupado()" (click)="salvarLegendas()">Salvar legendas e renderizar</button>
          @if (editado()) { <button type="button" class="sec" [disabled]="ocupado()" (click)="restaurar()">Voltar ao original</button> }
        </div>
      }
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
  renderizar = output<{ i: number; comentario: string }>();
  excluir = output<number>();

  private api = inject(ApiService);
  private vid = viewChild<ElementRef<HTMLVideoElement>>('vid');
  legendas = signal<Legenda[] | null>(null);
  editado = signal(false);
  carregando = signal(false);
  erroLeg = signal(false);
  rascunho = signal('');
  copiado = signal(false);
  private ultimoServidor: string | undefined;
  url = computed(() => `/media/${encodeURIComponent(this.pasta())}/${this.short().arquivo}?v=${this.short().v}#t=0.1`);
  item = () => ({ i: this.short().i, comentario: this.rascunho() });

  constructor() {
    // só sobrescreve o que o usuário digitou quando o servidor trouxer um comentário diferente
    effect(() => {
      const c = this.short().comentario;
      untracked(() => {
        if (c !== this.ultimoServidor) { this.ultimoServidor = c; this.rascunho.set(c); }
      });
    });
  }

  confirmarExcluir() {
    if (confirm(`Excluir o Short ${this.short().i}?`)) this.excluir.emit(this.short().i);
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
      next: (r) => { this.legendas.set(r.grupos); this.editado.set(r.editado); this.carregando.set(false); },
      error: () => { this.erroLeg.set(true); this.carregando.set(false); },
    });
  }

  mudar(i: number, texto: string) {
    this.legendas.update((l) => l!.map((g, k) => (k === i ? { ...g, texto } : g)));
  }

  ir(t: number) {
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

  seg(t: number) { return `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`; }

  valor(e: Event) { return (e.target as HTMLInputElement | HTMLTextAreaElement).value; }
  mm(t: number) { return `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`; }
}
