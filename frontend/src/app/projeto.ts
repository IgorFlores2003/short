import { Component, computed, inject, input, viewChildren } from '@angular/core';
import { ApiService, Projeto } from './api.service';
import { ShortCard } from './short-card';

@Component({
  selector: 'app-projeto',
  imports: [ShortCard],
  template: `
    <section class="card">
      <div class="projhead">
        <h2>{{ titulo() }} · {{ projeto().shorts.length }} Shorts</h2>
        <div class="row">
          <button type="button" class="sec" (click)="api.abrir(projeto().nome).subscribe()">Abrir pasta</button>
          <button type="button" [disabled]="ocupado()" (click)="renderizar(todos())">Salvar e renderizar todos</button>
        </div>
      </div>
      <div class="grid">
        @for (s of projeto().shorts; track s.i) {
          <app-short [short]="s" [pasta]="projeto().nome" [ocupado]="ocupado()"
            (renderizar)="renderizar([$event])" (excluir)="excluir($event)" />
        }
      </div>
    </section>
  `,
})
export class ProjetoView {
  api = inject(ApiService);
  projeto = input.required<Projeto>();
  cards = viewChildren(ShortCard);
  ocupado = computed(() => this.api.estado()?.job.rodando ?? false);
  titulo = computed(() => this.projeto().nome.replace('shorts_', '').replace(/_/g, ' '));
  todos = () => this.cards().map((c) => c.item());

  excluir(i: number) {
    this.api.excluir(this.projeto().nome, i).subscribe((r) => {
      if (!r.ok) alert('Aguarde o processo atual terminar.');
      this.api.atualizar();
    });
  }

  renderizar(itens: { i: number; comentario: string }[]) {
    const pasta = this.projeto().nome;
    this.api.salvar(pasta, itens).subscribe(() =>
      this.api.renderizar(pasta, itens.map((x) => x.i)).subscribe((r) => {
        if (!r.ok) alert('Já existe um processo rodando.');
        this.api.atualizar();
      }),
    );
  }
}
