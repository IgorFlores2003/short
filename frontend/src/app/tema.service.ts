import { Injectable, signal } from '@angular/core';

@Injectable({ providedIn: 'root' })
export class TemaService {
  readonly tema = signal<'light' | 'dark'>(
    document.documentElement.dataset['theme'] === 'dark' ? 'dark' : 'light',
  );

  alternar() {
    const novo = this.tema() === 'dark' ? 'light' : 'dark';
    this.tema.set(novo);
    document.documentElement.dataset['theme'] = novo;
    localStorage.setItem('tema', novo);
  }
}
