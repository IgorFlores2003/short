import { HttpClient } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';

export interface Corte {
  i: number;
  arquivo: string | null;
  v: number;
  inicio: number;
  fim: number;
  comentario: string;
  final?: number;
  motivo?: string;
  texto?: string;
}
export interface Legenda { ini: number; fim: number; texto: string; }
export interface Projeto { nome: string; shorts: Corte[]; }
export interface Progresso { etapa: number; pct: number; texto: string; restante: number | null; decorrido: number; }
export interface Job { rodando: boolean; titulo: string; log: string[]; ok: boolean | null; progresso: Progresso; }
export interface Perfil { nome?: string; linkedin?: string; }
export interface Estado { job: Job; projetos: Projeto[]; perfil: Perfil; }
export interface Opcoes {
  video: string; qtd: number; min: number; max: number;
  modelo: string; modo: string; nomes: string; musica: string;
}
interface Resposta { ok?: boolean; erro?: string; video?: string; }

/** Conversa com o servidor Python (servidor.py). Sempre envia JSON, que o servidor exige. */
@Injectable({ providedIn: 'root' })
export class ApiService {
  private http = inject(HttpClient);
  readonly estado = signal<Estado | null>(null);
  readonly offline = signal(false);

  constructor() {
    this.atualizar();
    setInterval(() => this.atualizar(), 1500);
  }

  atualizar() {
    this.http.get<Estado>('/api/estado').subscribe({
      next: (e) => { this.estado.set(e); this.offline.set(false); },
      error: () => this.offline.set(true),
    });
  }

  private post(url: string, corpo: object = {}) {
    return this.http.post<Resposta>(url, corpo);
  }
  escolherVideo() { return this.post('/api/escolher'); }
  gerar(o: Opcoes) { return this.post('/api/gerar', o); }
  parar() { return this.post('/api/parar'); }
  abrir(pasta: string) { return this.post('/api/abrir', { pasta }); }
  salvar(pasta: string, itens: { i: number; comentario: string }[]) {
    return this.post('/api/salvar', { pasta, itens });
  }
  legendas(pasta: string, i: number) {
    return this.http.get<{ grupos: Legenda[]; editado: boolean }>('/api/legendas', { params: { pasta, i } });
  }
  salvarLegendas(pasta: string, i: number, grupos: Legenda[]) {
    return this.post('/api/legendas', { pasta, i, grupos });
  }
  restaurarLegendas(pasta: string, i: number) {
    return this.post('/api/legendas/restaurar', { pasta, i });
  }
  excluir(pasta: string, i: number) {
    return this.post('/api/excluir', { pasta, i });
  }
  renderizar(pasta: string, indices: number[]) {
    return this.post('/api/renderizar', { pasta, indices });
  }
}
