import { Component, computed, inject } from '@angular/core';
import { ApiService } from './api.service';

const ETAPAS = ['Transcrição', 'Cenas', 'IA escolhe', 'Renderização'];

@Component({
  selector: 'app-progresso',
  template: `
    @if (visivel()) {
      <section class="card">
        <h2>{{ job()!.titulo || 'Processando' }}</h2>
        <div class="pct">
          <strong>{{ prog().pct }}%</strong>
          <span>{{ prog().texto }}</span>
        </div>
        <div class="bar" role="progressbar" [attr.aria-valuenow]="prog().pct" aria-valuemin="0" aria-valuemax="100">
          <i [style.width.%]="prog().pct"></i>
        </div>
        <div class="steps">
          @for (n of etapas; track n; let i = $index) {
            <span class="step" [class.on]="job()!.rodando && i === prog().etapa"
              [class.done]="i < prog().etapa || prog().etapa === 4">{{ i + 1 }}. {{ n }}</span>
          }
        </div>
        <pre>{{ linhas() }}</pre>
        @if (job()!.rodando) {
          <div class="row" style="margin-top:12px">
            <button type="button" class="sec" (click)="api.parar().subscribe()">Parar</button>
          </div>
        } @else if (job()!.ok === true) {
          <div class="msg ok">Pronto! Os Shorts estão logo abaixo.</div>
        } @else if (job()!.ok === false) {
          <div class="msg err">Algo deu errado ou foi interrompido. Veja o registro acima.</div>
        }
      </section>
    }
  `,
  styles: `
    .pct { display:flex; align-items:baseline; gap:12px; margin-bottom:8px; }
    .pct strong { font-size:28px; font-weight:650; font-variant-numeric:tabular-nums; min-width:3.2ch; }
    .pct span { color:var(--mut); }
    .bar { height:8px; margin-bottom:14px; }
  `,
})
export class Progresso {
  api = inject(ApiService);
  etapas = ETAPAS;
  private ruido = /HF Hub|MPS backend|unauthenticated/;
  job = computed(() => this.api.estado()?.job ?? null);
  visivel = computed(() => !!this.job() && (this.job()!.rodando || this.job()!.log.length > 0));
  prog = computed(() => this.job()?.progresso ?? { etapa: -1, pct: 0, texto: '' });
  linhas = computed(() => (this.job()?.log ?? []).filter((l) => !this.ruido.test(l)).slice(-60).join('\n'));
}
