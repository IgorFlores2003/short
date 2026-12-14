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
        <div class="tempo">
          @if (job()!.rodando) {
            <span>Tempo restante: <b>{{ restante() }}</b></span>
          }
          <span>Decorrido: <b>{{ dur(prog().decorrido) }}</b></span>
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
        } @else if (job()!.parado) {
          <div class="msg">Interrompido. Os Shorts continuam como estavam e já dá para renderizar de novo.</div>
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
    .tempo { display:flex; gap:18px; font-size:13px; color:var(--mut); margin-bottom:8px; }
    .tempo b { color:var(--txt); font-weight:600; font-variant-numeric:tabular-nums; }
  `,
})
export class Progresso {
  api = inject(ApiService);
  etapas = ETAPAS;
  private ruido = /HF Hub|MPS backend|unauthenticated/;
  job = computed(() => this.api.estado()?.job ?? null);
  visivel = computed(() => !!this.job() && (this.job()!.rodando || this.job()!.log.length > 0));
  restante = computed(() => {
    const r = this.prog().restante;
    if (r === null || r === undefined) return 'calculando…';
    if (r < 45) return 'menos de 1 min';
    return '~' + this.dur(r);
  });
  dur(seg: number) {
    const h = Math.floor(seg / 3600), m = Math.floor((seg % 3600) / 60), s = seg % 60;
    if (h) return `${h} h ${String(m).padStart(2, '0')} min`;
    if (m) return `${m} min ${String(s).padStart(2, '0')} s`;
    return `${s} s`;
  }
  prog = computed(() => this.job()?.progresso ?? { etapa: -1, pct: 0, texto: '', restante: null, decorrido: 0 });
  linhas = computed(() => (this.job()?.log ?? []).filter((l) => !this.ruido.test(l)).slice(-60).join('\n'));
}
