import { Component, computed, effect, input, output, signal, untracked } from '@angular/core';
import { Corte } from './api.service';

@Component({
  selector: 'app-short',
  host: { class: 'short' },
  styles: `.nota { font-size:12px; color:var(--mut); line-height:1.4; }
    summary { cursor:pointer; font-size:13px; color:var(--mut); }
    details pre { margin:8px 0; max-height:none; }`,
  template: `
    @if (short().arquivo) {
      <video controls preload="metadata" [src]="url()"></video>
    } @else {
      <div class="vazio">Sem arquivo</div>
    }
    <div class="t"><b>Short {{ short().i }}</b><span>{{ mm(short().inicio) }}–{{ mm(short().fim) }} do original</span></div>
    @if (short().final) {
      <div class="nota" [title]="short().motivo ?? ''">Nota {{ short().final }}/10 — {{ short().motivo }}</div>
    }
    <textarea [value]="rascunho()" (input)="rascunho.set(valor($event))"></textarea>
    <button type="button" class="sec" [disabled]="ocupado()" (click)="renderizar.emit(item())">Salvar e renderizar</button>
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

  copiar() {
    navigator.clipboard.writeText(this.short().texto ?? '').then(() => {
      this.copiado.set(true);
      setTimeout(() => this.copiado.set(false), 1500);
    });
  }

  valor(e: Event) { return (e.target as HTMLTextAreaElement).value; }
  mm(t: number) { return `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`; }
}
