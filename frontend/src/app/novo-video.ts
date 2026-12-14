import { Component, computed, inject, signal } from '@angular/core';
import { ApiService } from './api.service';

@Component({
  selector: 'app-novo-video',
  template: `
    <section class="card">
      <h2>Novo vídeo</h2>
      <div class="row">
        <label class="grow">Vídeo
          <div style="display:flex;gap:8px">
            <input style="flex:1" [value]="video()" (input)="video.set(valor($event))"
              placeholder="Clique em “Escolher vídeo…” ou cole o caminho do arquivo">
            <button type="button" class="sec" (click)="escolher()">Escolher vídeo…</button>
          </div>
        </label>
      </div>
      <div class="row" style="margin-top:12px">
        <label>Qtd. de Shorts
          <input type="number" min="1" max="20" style="width:110px" [value]="qtd()" (input)="qtd.set(+valor($event))"></label>
        <label>Mín. (seg)
          <input type="number" min="10" max="90" style="width:90px" [value]="min()" (input)="min.set(+valor($event))" (blur)="ajustar()"></label>
        <label>Máx. (seg)
          <input type="number" min="15" max="180" style="width:90px" [value]="max()" (input)="max.set(+valor($event))" (blur)="ajustar()"></label>
        <label>Qualidade da transcrição
          <select (change)="modelo.set(valor($event))">
            <option value="small" [selected]="modelo() === 'small'">Rápida (small)</option>
            <option value="medium" [selected]="modelo() === 'medium'">Recomendada (medium, tempos mais precisos)</option>
            <option value="base" [selected]="modelo() === 'base'">Muito rápida (base)</option>
          </select></label>
        <label>Enquadramento
          <select (change)="modo.set(valor($event))">
            <option value="fundo" [selected]="modo() === 'fundo'">Vídeo inteiro + fundo desfocado</option>
            <option value="preencher" [selected]="modo() === 'preencher'">Preencher tela (corta laterais)</option>
          </select></label>
        <label>Música de fundo
          <select (change)="musica.set(valor($event))">
            <option value="auto" [selected]="musica() === 'auto'">Usar a pasta musicas/</option>
            <option value="nenhuma" [selected]="musica() === 'nenhuma'">Sem música</option>
          </select></label>
      </div>
      <div class="row" style="margin-top:12px">
        <label class="grow">Nomes próprios do vídeo (opcional) — separe por vírgula. Para corrigir um erro: errado=certo
          <input [value]="nomes()" (input)="nomes.set(valor($event))"
            placeholder="Ex.: Malfoy, Hagrid, Hogwarts, Malfoi=Malfoy"></label>
        <button type="button" [disabled]="ocupado()" (click)="gerar()">Gerar Shorts</button>
      </div>
    </section>
  `,
})
export class NovoVideo {
  private api = inject(ApiService);
  video = signal('');
  qtd = signal(5);
  min = signal(60);
  max = signal(60);
  modelo = signal('medium');
  modo = signal('fundo');
  nomes = signal('');
  musica = signal('auto');
  ocupado = computed(() => this.api.estado()?.job.rodando ?? false);

  ajustar() {
    this.min.set(Math.max(10, Math.min(120, Math.round(this.min()) || 60)));
    this.max.set(Math.max(this.min(), Math.min(180, Math.round(this.max()) || 60)));
  }

  valor(e: Event) { return (e.target as HTMLInputElement).value; }

  escolher() {
    this.api.escolherVideo().subscribe((r) => { if (r.video) this.video.set(r.video); });
  }

  gerar() {
    if (!this.video().trim()) { alert('Escolha um vídeo primeiro.'); return; }
    // mantém os valores dentro de limites que fazem sentido (evita Short de 1 segundo)
    this.qtd.set(Math.max(1, Math.min(20, Math.round(this.qtd()) || 5)));
    this.min.set(Math.max(10, Math.min(120, Math.round(this.min()) || 60)));
    this.max.set(Math.max(this.min(), Math.min(180, Math.round(this.max()) || 60)));
    this.api.gerar({
      video: this.video().trim(), qtd: this.qtd(), min: this.min(), max: this.max(),
      modelo: this.modelo(), modo: this.modo(), nomes: this.nomes(), musica: this.musica(),
    }).subscribe({
      next: (r) => { if (!r.ok) alert('Já existe um processo rodando.'); this.api.atualizar(); },
      error: (e) => alert(e.error?.erro ?? 'Não foi possível iniciar.'),
    });
  }
}
