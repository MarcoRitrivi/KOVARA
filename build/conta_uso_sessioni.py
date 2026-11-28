#!/usr/bin/env python3
"""Conta le chiamate agli strumenti KOVARA nei file di sessione di Pi.

Serve a dare una base numerica alla domanda "conviene usare KOVARA?": non
opinioni, ma quali esperti sono stati usati davvero per costruire questo sito.

Scansiona i JSONL di ~/.pi/agent/sessions e conta:
  - le chiamate per strumento (kovara_run_task, kovara_memory_search, ...)
  - i `kind` richiesti nei task (image, web, ocr, code, general, vision, ...)

Nota di onesta': in alcuni record l'input e' salvato come stringa serializzata.
Lo script tenta di decodificarla; se non ci riesce il `kind` di quel record non
viene contato, quindi i `kind` possono essere piu' pochi delle chiamate.

Uso:
  python3 build/conta_uso_sessioni.py             # sessioni della cartella corrente
  python3 build/conta_uso_sessioni.py --tutte     # tutte le cartelle di sessione
  python3 build/conta_uso_sessioni.py --cartella /home/marco/.pi/agent/sessions/--home-marco-test--
"""
import argparse
import collections
import json
import pathlib


def cartella_predefinita():
    nome = '--' + pathlib.Path.cwd().as_posix().strip('/').replace('/', '-') + '--'
    return pathlib.Path.home() / '.pi' / 'agent' / 'sessions' / nome


def strumenti_e_kind(riga):
    """Restituisce (nomi_strumenti, kind) trovati in una riga JSON gia' parsesita."""
    nomi, kind = [], []

    def parse_input(val):
        if isinstance(val, dict):
            return val
        if isinstance(val, str) and val.strip().startswith('{'):
            try:
                return json.loads(val)
            except json.JSONDecodeError:
                return None
        return None

    def walk(x):
        if isinstance(x, dict):
            n = x.get('name') or x.get('toolName') or x.get('tool')
            if isinstance(n, str) and n.startswith('kovara_'):
                nomi.append(n)
                inp = parse_input(x.get('input') or x.get('arguments') or x.get('args'))
                if inp and isinstance(inp.get('kind'), str):
                    kind.append(inp['kind'])
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(riga)
    return nomi, kind


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cartella', default=None, help='cartella di sessione da leggere')
    ap.add_argument('--tutte', action='store_true', help='leggi tutte le cartelle di sessione')
    a = ap.parse_args()

    radice = pathlib.Path.home() / '.pi' / 'agent' / 'sessions'
    if a.cartella:
        cartelle = [pathlib.Path(a.cartella)]
    elif a.tutte:
        cartelle = sorted(p for p in radice.iterdir() if p.is_dir())
    else:
        cartelle = [cartella_predefinita()]

    totali = collections.Counter()
    kinds = collections.Counter()
    file_contati = 0
    righe_tot = 0

    for cartella in cartelle:
        if not cartella.is_dir():
            print(f'cartella non trovata: {cartella}')
            continue
        for f in sorted(cartella.glob('*.jsonl')):
            file_contati += 1
            c_strum = collections.Counter()
            c_kind = collections.Counter()
            righe = 0
            for linea in f.read_text(encoding='utf-8', errors='replace').splitlines():
                linea = linea.strip()
                if not linea:
                    continue
                righe += 1
                try:
                    obj = json.loads(linea)
                except json.JSONDecodeError:
                    continue
                nomi, kind = strumenti_e_kind(obj)
                c_strum.update(nomi)
                c_kind.update(kind)
            righe_tot += righe
            totali.update(c_strum)
            kinds.update(c_kind)
            print(f'{f.name[:34]:34s} righe {righe:5d}  ' +
                  '  '.join(f'{k} {v}' for k, v in sorted(c_strum.items())))
            if c_kind:
                print(f'{"":34s} kind: ' +
                      '  '.join(f'{k} {v}' for k, v in sorted(c_kind.items(), key=lambda x: -x[1])))

    print()
    print(f'cartelle {len(cartelle)} | file {file_contati} | righe {righe_tot}')
    print('totale strumenti:')
    for k, v in totali.most_common():
        print(f'  {k:24s} {v}')
    print('totale kind nei task:')
    for k, v in kinds.most_common():
        print(f'  {k:24s} {v}')
    print(f'chiamate kovara_run_task: {totali.get("kovara_run_task", 0)} | '
          f'kind contati: {sum(kinds.values())}')


if __name__ == '__main__':
    main()
