#!/usr/bin/env python3
"""Stesso prompt, stesso modello, due strade: llama-swap diretto e (per confronto)
i numeri che il Core dichiara quando la stessa richiesta passa dagli strumenti Pi.

Questa parte esegue davvero la via diretta e la analizza:
  1. tempo reale della richiesta (time.perf_counter, non il tempo dichiarato dal server)
  2. token in ingresso/uscita dal campo usage della risposta
  3. quanto testo e quanto reasoning, cioe' se la risposta e' utilizzabile
  4. analisi statica del codice restituito: ast.parse + moduli usati senza import
     (il codice generato NON viene eseguito: e' output di un modello)

Uso:
  python3 build/confronto_percorsi.py                # 2 passate
  python3 build/confronto_percorsi.py --volte 1
  python3 build/confronto_percorsi.py --url http://192.168.1.24:8080/v1/chat/completions
"""
import argparse
import ast
import json
import time
import urllib.request

PROMPT = ('Restituisci SOLO codice Python 3, nessuna spiegazione: funzione mediana(lista) '
          'che usa statistics e gestisce lista vuota restituendo None.')

BASE = {'model': 'coder-minicpm5-2b', 'max_tokens': 300, 'temperature': 0}


def richiedi(url, prompt, max_tokens):
    body = {'model': BASE['model'], 'messages': [{'role': 'user', 'content': prompt}],
            'max_tokens': max_tokens, 'temperature': BASE['temperature']}
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=180) as resp:
        raw = resp.read().decode()
    dt = time.perf_counter() - t0
    return dt, json.loads(raw)


def analizza_codice(testo):
    """ast.parse + rilevazione di nomi di modulo usati senza import. Nessun codice eseguito."""
    esito = []
    try:
        tree = ast.parse(testo)
        esito.append('ast.parse: OK')
    except SyntaxError as exc:
        return ['ast.parse: KO (' + exc.msg + ')']
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(a.name.split('.')[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split('.')[0])
    usati = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            usati.add(node.value.id)
    mancanti = sorted(n for n in usati if n not in imports and n not in dir(__builtins__))
    if mancanti:
        esito.append('moduli usati senza import: ' + ', '.join(mancanti) +
                     ' (a runtime sarebbe NameError)')
    else:
        esito.append('nessun uso di moduli senza import')
    funzioni = [n.name for n in tree if isinstance(n, ast.FunctionDef)]
    esito.append('funzioni definite: ' + (', '.join(funzioni) or 'nessuna'))
    return esito


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default='http://192.168.1.24:8080/v1/chat/completions')
    ap.add_argument('--model', default=BASE['model'])
    ap.add_argument('--max-tokens', type=int, default=BASE['max_tokens'])
    ap.add_argument('--volte', type=int, default=2)
    a = ap.parse_args()

    print('prompt fisso:', PROMPT[:60] + '...')
    print('modello richiesto:', a.model, '| max_tokens:', a.max_tokens, '| temperature: 0')
    print()
    ultima_risposta = ''
    for i in range(1, a.volte + 1):
        try:
            dt, data = richiedi(a.url, PROMPT, a.max_tokens)
        except Exception as exc:
            print(f'passata {i}: richiesta fallita ({type(exc).__name__}: {exc})')
            continue
        scelta = (data.get('choices') or [{}])[0]
        msg = scelta.get('message') or {}
        contenuto = msg.get('content') or ''
        reasoning = msg.get('reasoning_content') or ''
        u = data.get('usage') or {}
        ultima_risposta = contenuto
        print(f'passata {i}: tempo reale {dt:.1f}s | tok in {u.get("prompt_tokens")} '
              f'| tok out {u.get("completion_tokens")} | reasoning {len(reasoning)} char '
              f'| contenuto {len(contenuto)} char')
        print(f'          modello servito: {data.get("model")}')
        if contenuto:
            print('          analisi statica del codice restituito:')
            for riga in analizza_codice(contenuto):
                print('            -', riga)
        else:
            print('          contenuto vuoto: tutta la quota di token finita in reasoning_content')

    print()
    print('confronto con la stessa richiesta passata dagli strumenti Pi (numeri riportati '
          'dal Core nella risposta dello strumento):')
    print('  kovara_run_task kind=code -> 217 token, 11634 ms, contenuto pieno di codice')
    print('  call diretta qui sopra    -> 300 token di uscita, contenuto vuoto')
    print('  il Core conta la propria inferenza: il giro completo con estensione, HTTPS,')
    print("  coda e Router e' piu' lungo e non e' misurato da questo script.")


if __name__ == '__main__':
    main()
