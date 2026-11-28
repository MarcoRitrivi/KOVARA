#!/usr/bin/env python3
"""Contrasto reale dei testi della pagina, misurato dal DOM renderizzato.

Non legge i valori scritti nel CSS: apre la pagina in Chromium headless, prende
getComputedStyle().color e il background effettivo salendo di genitore fino a un
colore non trasparente (se nessuno, usa --fondo), e calcola il rapporto WCAG.

Serve a verificare righe tipo "tutti i testi sopra 7:1" senza crederci sulla parola.

Uso:
  python3 build/misura_contrasti.py
  python3 build/misura_contrasti.py --selettori "p,li,td,th,h1,h2,h3,.tab td.mono"
  python3 build/misura_contrasti.py --soglia 7 --fondo "#07090d"
"""
import argparse
import json
import pathlib
import re
import subprocess
import sys
import tempfile

BROWSER = 'chromium' if pathlib.Path('/usr/bin/chromium').exists() else '/snap/bin/chromium'


def luminanza(rgb):
    def canale(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = canale(rgb[0]), canale(rgb[1]), canale(rgb[2])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b

def rapporto(a, b):
    la, lb = luminanza(a), luminanza(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def parse_rgb(testo):
    n = [float(x) for x in re.findall(r'[\d.]+', testo)[:4]]
    if len(n) < 3:
        return None
    a = n[3] if len(n) >= 4 else 1.0
    return (n[0], n[1], n[2], a)


def compose(sfondo, base):
    """Il fondo puo' essere semitrasparente: va compositer sulla base, altrimenti
    un rgba(255,255,255,0.03) verrebbe letto come bianco puro (errore di 14 punti)."""
    if sfondo is None:
        return base
    r, g, b, a = sfondo
    if a >= 1:
        return (r, g, b, 1.0)
    br, bg, bb, _ = base
    return (a * r + (1 - a) * br, a * g + (1 - a) * bg, a * b + (1 - a) * bb, 1.0)


def trasparente(testo):
    if 'rgba' in testo:
        v = re.findall(r'[\d.]+', testo)
        return len(v) >= 4 and float(v[3]) == 0
    return False


sonda = """
<script>
window.addEventListener('load', function () {
  var sel = JSON.parse(decodeURIComponent('%s'));
  var out = [];
  var visti = new Set();
  document.querySelectorAll(sel).forEach(function (e) {
    var c = getComputedStyle(e);
    var bg = 'nessun fondo opaco';
    var n = e;
    while (n) {
      var b = getComputedStyle(n).backgroundColor;
      var t = getComputedStyle(n).backgroundImage;
      if (!/rgba\\(0, 0, 0, 0\\)/.test(b) && t !== 'none') { bg = 'gradiente su ' + b; break; }
      if (!/rgba\\(0, 0, 0, 0\\)/.test(b)) { bg = b; break; }
      if (t !== 'none') { bg = 'gradiente:' + t.slice(0, 200); break; }
      n = n.parentElement;
    }
    var chiave = c.color + '|' + bg + '|' + e.tagName;
    if (visti.has(chiave)) return;
    visti.add(chiave);
    var txt = (e.textContent || '').trim().slice(0, 28);
    out.push([e.tagName.toLowerCase() + (e.className ? '.' + e.className.split(' ')[0] : ''), txt, c.color, bg]);
  });
  var d = document.createElement('div');
  d.id = 'contrast-probe';
  d.textContent = JSON.stringify(out);
  document.body.appendChild(d);
});
</script>
"""


def pagina_locale(src: pathlib.Path) -> pathlib.Path:
    """Copia leggera della pagina. Va sotto ~/test perche' il Chromium snapconfina
    l'accesso ai file: da /tmp non legge nulla e il dump esce vuoto."""
    base = pathlib.Path.home() / 'test'
    base.mkdir(exist_ok=True)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='kovara-contrast-', dir=base))
    for nome in ('index.html', 'README.md'):
        if (src / nome).exists():
            (tmp / nome).write_bytes((src / nome).read_bytes())
    for cartella in ('assets', 'docs'):
        if (src / cartella).exists():
            (tmp / cartella).symlink_to(src / cartella)
    return tmp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--site', default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument('--selettori', default='h1,h2,h3,p,li,td,th,figcaption,a.btn')
    ap.add_argument('--soglia', type=float, default=7.0, help='rapporto minimo considerato ok')
    ap.add_argument('--fondo', default='#07090d', help='fondo di riserva se nessuno e\' opaco')
    a = ap.parse_args()

    src = pathlib.Path(a.site)
    page = pagina_locale(src)
    sel_js = json.dumps(a.selettori)
    quoted = ''.join(f'%{ord(ch):02X}' for ch in sel_js)
    html = page.joinpath('index.html').read_text(encoding='utf-8')
    page.joinpath('index.html').write_text(
        html.replace('</body>', (sonda % quoted) + '\n</body>'), encoding='utf-8')

    r = subprocess.run([BROWSER, '--headless=new', '--no-sandbox', '--disable-gpu', '--hide-scrollbars',
                        '--window-size=1280,2400', '--virtual-time-budget=20000', '--dump-dom',
                        f'file://{page}/index.html?static=1'], capture_output=True, text=True, timeout=220)
    m = re.search(r'id="contrast-probe">(.*?)</div>', r.stdout, re.DOTALL)
    subprocess.run(['rm', '-rf', str(page)])
    if not m:
        print('nessuna misura: il probe non ha prodotto risultati')
        sys.exit(1)

    fondo_riserva = tuple(int(a.fondo.lstrip('#')[i:i + 2], 16) for i in (0, 2, 4)) + (1.0,)
    righe = json.loads(m.group(1))
    stampati = 0
    peggio = None
    esito = 'OK'
    print("metodo: colore testo da getComputedStyle; il fondo e' la catena dei genitori")
    print("        compositer sul fondo pagina; per i gradienti si usa lo stop peggiore")
    print(f'{"elemento":26s} {"colore":22s} {"fondo compositer":22s} {"rapporto":9s} testo')
    for tag, txt, colore, sfondo in righe:
        rgb = parse_rgb(colore)
        if rgb is None:
            continue
        if sfondo.startswith('gradiente:'):
            stop = [compose(parse_rgb(x), fondo_riserva) for x in re.findall(r'rgba?\([^)]*\)', sfondo)]
            stop = [s for s in stop if s]
            if not stop:
                stop = [fondo_riserva]
            ratio = min(rapporto(rgb, s) for s in stop)
            nota_bg = f'gradiente, {len(stop)} stop'
        elif sfondo == 'nessun fondo opaco' or 'gradiente su' in sfondo:
            ratio = rapporto(rgb, fondo_riserva)
            nota_bg = 'fondo pagina'
        else:
            bg = compose(parse_rgb(sfondo), fondo_riserva)
            ratio = rapporto(rgb, bg)
            nota_bg = sfondo if len(sfondo) < 22 else sfondo[:21]
        flag = '' if ratio >= a.soglia else '  <-- SOTTO SOGLIA'
        if ratio < a.soglia:
            esito = 'DA CORREGGERE'
        if peggio is None or ratio < peggio[0]:
            peggio = (ratio, tag, txt)
        stampati += 1
        print(f'{tag:26s} {colore:22s} {nota_bg:22s} {ratio:6.1f}:1  {txt[:28]}{flag}')
    print()
    print(f'coppie colore/fondo distinte: {stampati} | soglia {a.soglia:.1f}:1 | esito: {esito}')
    if peggio:
        print(f'rapporto peggiore: {peggio[0]:.1f}:1 su {peggio[1]} ("{peggio[2]}")')


if __name__ == '__main__':
    main()
