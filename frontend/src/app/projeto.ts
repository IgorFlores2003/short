import { Component, HostListener, computed, inject, input, signal, viewChildren } from '@angular/core';
import { ApiService, FILTROS, FONTES, Projeto } from './api.service';
import { ShortCard } from './short-card';

@Component({
  selector: 'app-projeto',
  imports: [ShortCard],
  styles: `.btnarq { cursor:pointer; padding:6px 10px; border:1px solid var(--line); border-radius:4px; background:var(--sec); font-size:13px; font-weight:500; } .pedido { display:flex; gap:8px; margin:12px 0; flex-wrap:wrap; } .pedido input { flex:1; min-width:220px; } .pedido input.ini { flex:none; min-width:0; width:190px; } .ajustes { margin:12px 0; } .ajustes summary { cursor:pointer; font-size:14px; color:var(--mut); } .aj { display:flex; gap:20px; flex-wrap:wrap; align-items:flex-start; margin-top:10px; } .campos { display:flex; flex-direction:column; gap:12px; min-width:240px; flex:1; } .campos label { display:flex; flex-direction:column; gap:4px; font-size:13px; color:var(--mut); } .campos b { color:var(--txt); } .nota { font-size:12px; color:var(--mut); margin:0; } figure { margin:0; text-align:center; font-size:12px; color:var(--mut); } figure img { border-radius:8px; border:1px solid var(--line); height:auto; } .fundo { position:fixed; inset:0; background:rgba(0,0,0,.6); display:grid; place-items:center; z-index:50; padding:16px; } .modal { background:var(--card, #1c1c1e); color:var(--txt); border:1px solid var(--line); border-radius:12px; padding:20px; max-width:380px; width:100%; box-shadow:0 20px 60px rgba(0,0,0,.5); } .modal h3 { margin:0 0 8px; font-size:17px; } .modal p { margin:0 0 16px; color:var(--mut); font-size:14px; line-height:1.4; } .modal .row { justify-content:flex-end; } .perigo { background:#d93025; border-color:#d93025; color:#fff; } .fonte { display:flex; align-items:center; gap:6px; font-size:13px; color:var(--mut); } .fonte select { padding:6px 8px; } .fonte button { padding:4px 9px; } .fonte output { min-width:52px; text-align:center; color:var(--txt); }`,
  template: `
    <section class="card">
      <div class="projhead">
        <h2>{{ titulo() }} · {{ projeto().shorts.length }} Shorts</h2>
        <div class="row">
          <label class="fonte">Fonte
            <select (change)="mudarFonte($event)" [disabled]="ocupado()" aria-label="Fonte das legendas">
              @for (f of fontes(); track f) { <option [value]="f" [selected]="f === projeto().fonte">{{ f }}</option> }
            </select>
          </label>
          <label class="sec btnarq" title="Adicione um arquivo .ttf ou .otf">+ Fonte
            <input type="file" accept=".ttf,.otf" hidden (change)="adicionarFonte($event)">
          </label>
          @if (fonteMsg()) { <span class="msg err">{{ fonteMsg() }}</span> }
          <span class="fonte" title="Desloca as legendas de todos os Shorts. Vale depois de Renderizar de novo.">Sincronia
            <button type="button" class="sec" [disabled]="ocupado()" (click)="sync(-0.1)" aria-label="Legendas mais cedo">◀</button>
            <output>{{ syncTxt() }}</output>
            <button type="button" class="sec" [disabled]="ocupado()" (click)="sync(0.1)" aria-label="Legendas mais tarde">▶</button>
          </span>
          <button type="button" class="sec" (click)="api.abrir(projeto().nome).subscribe()">Abrir pasta</button>
          <button type="button" class="sec" [disabled]="ocupado() || !projeto().shorts.length" (click)="apagar.set('todos')">Excluir todos</button>
          <button type="button" [disabled]="ocupado()" (click)="renderizar(todos())">Salvar e renderizar todos</button>
        </div>
      </div>
      <details class="ajustes" (toggle)="abrirPost($event)">
        <summary>Postagem no YouTube (filme, onde assistir, direitos autorais)</summary>
        <div class="campos" style="max-width:560px;margin-top:10px">
          <label>Nome do filme
            <input [value]="filme()" (input)="filme.set(valor($event))" maxlength="120" placeholder="Ex.: Harry Potter e a Pedra Filosofal"></label>
          <label>Onde assistir (opcional)
            <input [value]="onde()" (input)="onde.set(valor($event))" maxlength="300"
              placeholder="Ex.: Max, Prime Video. Em branco = link de busca (JustWatch)"></label>
          <p class="nota">Cada Short tem título, descrição, onde assistir, aviso de direitos autorais e hashtags prontos para copiar. A lista de serviços muda com o tempo, por isso o padrão é um link que mostra onde o filme está hoje.</p>
          <div><button type="button" class="sec" [disabled]="ocupado()" (click)="salvarPost()">Atualizar textos de todos os Shorts</button></div>
        </div>
      </details>
      <form class="pedido" (submit)="$event.preventDefault(); pedir()">
        <input [value]="desc()" (input)="desc.set(valor($event))" maxlength="300" [disabled]="ocupado()"
          placeholder="Quer uma cena específica? Ex.: quando o Harry conhece o Rony" aria-label="Cena que você quer">
        <input class="ini" [value]="inicioMan()" (input)="inicioMan.set(valor($event))" maxlength="8" [disabled]="ocupado()"
          placeholder="Início (opcional) ex.: 70:30" title="Se você sabe o minuto em que a cena começa, informe: o Short começa exatamente aí. Útil para cenas de ação, quase sem fala." aria-label="Minuto de início (opcional)">
        <button type="submit" [disabled]="ocupado() || desc().trim().length < 3">Criar Short dessa cena</button>
      </form>
      <details class="ajustes" (toggle)="abrirAjustes($event)">
        <summary>Aparência e áudio (fonte, filtro, volumes)</summary>
        <div class="aj">
          <div class="campos">
            <label>Filtro do vídeo
              <select (change)="filtro($event)" aria-label="Filtro do vídeo">
                @for (f of filtros; track f) { <option [value]="f" [selected]="f === projeto().filtro">{{ f }}</option> }
              </select></label>
            <label>Volume da voz: <b>{{ db(projeto().vol_voz) }}</b>
              <input type="range" min="-12" max="12" step="1" [value]="projeto().vol_voz" (change)="vol('vol_voz', $event)"></label>
            <label>Volume da música: <b>{{ db(projeto().vol_musica) }}</b>
              <input type="range" min="-12" max="12" step="1" [value]="projeto().vol_musica" (change)="vol('vol_musica', $event)"></label>
            <p class="nota">Vale depois de "Renderizar de novo" (em um Short ou em todos). Voz e música já saem equilibradas: use + ou − só para ajustar.</p>
          </div>
          @if (previaAberta()) {
            <figure>
              <img [src]="previa()" alt="Exemplo de como o Short fica" width="180" (error)="previaErro.set(true)" (load)="previaErro.set(false)" [hidden]="previaErro()">
              @if (previaErro()) { <div>Prévia indisponível. Reinicie o servidor e tente de novo.</div> }
              <figcaption>Exemplo (fonte, filtro e legenda)</figcaption>
            </figure>
          }
        </div>
      </details>
      <div class="grid">
        @for (s of projeto().shorts; track s.i) {
          <app-short [short]="s" [pasta]="projeto().nome" [fonte]="projeto().fonte" [ocupado]="ocupado()"
            (renderizar)="renderizar([$event])" (excluir)="pedirExcluir($event)" />
        }
      </div>
    </section>
    @if (apagar() !== null) {
      <div class="fundo" (click)="apagar.set(null)" (keydown.escape)="apagar.set(null)">
        <div class="modal" role="alertdialog" aria-modal="true" aria-labelledby="mt" (click)="$event.stopPropagation()">
          @if (apagar() === 'todos') {
            <h3 id="mt">Excluir todos os {{ projeto().shorts.length }} Shorts?</h3>
            <p>Todos os vídeos e textos para postar deste projeto serão apagados e não dá para desfazer.</p>
          } @else {
            <h3 id="mt">Excluir o Short {{ apagar() }}?</h3>
            <p>O vídeo e o texto para postar serão apagados e não dá para desfazer.</p>
          }
          <div class="row">
            <button type="button" class="sec" #cancelar (click)="apagar.set(null)">Cancelar</button>
            <button type="button" class="perigo" (click)="confirmarExcluir()">{{ apagar() === 'todos' ? 'Excluir todos' : 'Excluir' }}</button>
          </div>
        </div>
      </div>
    }
  `,
})
export class ProjetoView {
  api = inject(ApiService);
  projeto = input.required<Projeto>();
  cards = viewChildren(ShortCard);
  ocupado = computed(() => this.api.estado()?.job.rodando ?? false);
  titulo = computed(() => this.projeto().nome.replace('shorts_', '').replace(/_/g, ' '));
  todos = () => this.cards().map((c) => c.item());

  desc = signal('');
  inicioMan = signal('');
  filme = signal('');
  onde = signal('');
  abrirPost(e: Event) {
    if ((e.target as HTMLDetailsElement).open && !this.filme()) {
      this.filme.set(this.projeto().filme ?? '');
      this.onde.set(this.projeto().onde ?? '');
    }
  }
  salvarPost() {
    this.api.postagem(this.projeto().nome, this.filme().trim(), this.onde().trim()).subscribe((r) => {
      if (!r.ok) alert('Já existe um processo rodando.');
      this.api.atualizar();
    });
  }
  valor(e: Event) { return (e.target as HTMLInputElement).value; }
  pedir() {
    this.api.pedido(this.projeto().nome, this.desc().trim(), this.inicioMan().trim()).subscribe({
      next: (r) => {
        if (!r.ok) alert(r.erro ?? 'Já existe um processo rodando.');
        else { this.desc.set(''); this.inicioMan.set(''); }
        this.api.atualizar();
      },
      error: (e) => alert(e.error?.erro ?? 'Não foi possível criar o Short.'),
    });
  }
  fontes = computed(() => this.api.estado()?.fontes ?? FONTES);
  fonteMsg = signal('');
  adicionarFonte(e: Event) {
    const inp = e.target as HTMLInputElement;
    const arq = inp.files?.[0];
    inp.value = '';
    if (!arq) return;
    const leitor = new FileReader();
    leitor.onload = () => {
      const dados = String(leitor.result).split(',')[1] ?? '';
      this.api.adicionarFonte(arq.name, dados).subscribe({
        next: (r: any) => {
          this.fonteMsg.set('');
          this.api.definirFonte(this.projeto().nome, r.fonte).subscribe(() => this.api.atualizar());
        },
        error: (er) => this.fonteMsg.set(er.error?.erro ?? 'Não foi possível adicionar a fonte.'),
      });
    };
    leitor.readAsDataURL(arq);
  }
  filtros = FILTROS;
  previaAberta = signal(false);
  previaErro = signal(false);
  private tick = signal(0);
  previa = computed(() => {
    const p = this.projeto();
    return `/api/previa?pasta=${encodeURIComponent(p.nome)}&t=${this.tick()}-${encodeURIComponent(p.fonte + p.filtro)}`;
  });
  abrirAjustes(e: Event) { this.previaAberta.set((e.target as HTMLDetailsElement).open); }
  db(v: number) { return (v > 0 ? '+' : '') + (v ?? 0) + ' dB'; }
  filtro(e: Event) {
    this.api.ajustes(this.projeto().nome, { filtro: (e.target as HTMLSelectElement).value }).subscribe(() => this.api.atualizar());
  }
  vol(campo: 'vol_voz' | 'vol_musica', e: Event) {
    this.api.ajustes(this.projeto().nome, { [campo]: +(e.target as HTMLInputElement).value }).subscribe(() => this.api.atualizar());
  }
  syncTxt = () => { const v = this.projeto().sync ?? 0; return (v > 0 ? '+' : '') + v.toFixed(1).replace('.', ',') + ' s'; };

  sync(d: number) {
    const v = +((this.projeto().sync ?? 0) + d).toFixed(2);
    this.api.definirSync(this.projeto().nome, v).subscribe(() => this.api.atualizar());
  }

  mudarFonte(e: Event) {
    const f = (e.target as HTMLSelectElement).value;
    this.api.definirFonte(this.projeto().nome, f).subscribe(() => this.api.atualizar());
  }

  apagar = signal<number | 'todos' | null>(null);
  pedirExcluir(i: number) { this.apagar.set(i); }

  @HostListener('document:keydown.escape')
  fechar() { this.apagar.set(null); }

  confirmarExcluir() {
    const i = this.apagar();
    this.apagar.set(null);
    if (i === null) return;
    (i === 'todos' ? this.api.excluirTodos(this.projeto().nome) : this.api.excluir(this.projeto().nome, i)).subscribe((r) => {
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
