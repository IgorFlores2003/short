import { Component, computed, inject } from '@angular/core';
import { ApiService } from './api.service';
import { NovoVideo } from './novo-video';
import { Progresso } from './progresso';
import { ProjetoView } from './projeto';
import { TemaService } from './tema.service';

@Component({
  selector: 'app-root',
  imports: [NovoVideo, Progresso, ProjetoView],
  templateUrl: './app.html',
})
export class App {
  api = inject(ApiService);
  tema = inject(TemaService);
  projetos = computed(() => this.api.estado()?.projetos ?? []);
  perfil = computed(() => this.api.estado()?.perfil ?? {});
}
