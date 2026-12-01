"""Monta a página do app de leads V2.0 (26/11/2026).

pagina-v2.html (a fonte) + regras.js (as regras, as mesmas que a bancada testa) + os logos do app em uso (v1.5.1, SHA-256
conferido) = app-leads-v2.html, a página que o servidor V2.0 serve. As fontes ficam fora (o servidor as serve de
ferramentas\\app-leads\\fontes, os mesmos arquivos do app de hoje).

Uso:  python -I -B montar_app.py
Só regrava app-leads-v2.html se ele for uma montagem anterior deste script; recusa caracteres invisíveis.
"""
import hashlib
import re
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
FONTE, REGRAS, SAIDA = AQUI / "pagina-v2.html", AQUI / "regras.js", AQUI / "app-leads-v2.html"
APP_V151 = AQUI.parent.parent / "acompanhamento-leads.html"
SHA_APP_V151 = "f62bc1a64a143c76dbcecc209cfabde0e0ce011beb850f7d8bfa255f1545cd22"
MARCA = "<!-- Montado por montar_app.py a partir de pagina-v2.html e regras.js: não edite aqui. -->"
FONTE_SAIU, SAIDA_SAIU = AQUI / "pagina-saiu.html", AQUI / "saiu.html"
MARCA_SAIU = "<!-- Montado por montar_app.py a partir de pagina-saiu.html: não edite aqui. -->"


def _logos():
    app = APP_V151.read_bytes()
    if hashlib.sha256(app).hexdigest() != SHA_APP_V151:
        raise SystemExit("RECUSADO: o app de hoje não é o v1.5.1 conferido (os logos vêm dele)")
    logos = {}
    for classe in ("logo-light", "logo-dark"):
        achados = re.findall(rf'<img class="{classe}" alt="Zebuembryo" src="(data:image/png;base64,[A-Za-z0-9+/=]+)">', app.decode("utf-8"))
        if len(achados) != 1:
            raise SystemExit(f"RECUSADO: esperava 1 {classe} no app de hoje, achei {len(achados)}")
        logos[classe] = achados[0]
    return logos


def _limpo(html):
    # Nenhum caractere invisível ou de controle entra na página (U+200B..U+200F, U+FEFF, U+2028/9, controles C0)
    proibidos = {chr(c) for c in list(range(0x200B, 0x2010)) + [0xFEFF, 0x2028, 0x2029]}
    proibidos |= {chr(c) for c in range(0x00, 0x20) if c not in (0x09, 0x0A, 0x0D)}
    ruins = sorted({f"U+{ord(ch):04X}" for ch in html if ch in proibidos})
    if ruins:
        raise SystemExit(f"RECUSADO: caracteres invisíveis: {', '.join(ruins)}")
    return html


def montar_saiu(logos):
    """Release 2.1 (01/12/2026): a página depois de "Sair", com os mesmos logos."""
    fonte = FONTE_SAIU.read_text(encoding="utf-8")
    for marca in ("__LOGO__", "__LOGO_ESCURO__"):
        if fonte.count(marca) != 1:
            raise SystemExit(f"RECUSADO: {FONTE_SAIU.name} tem {fonte.count(marca)} vez(es) {marca}, esperava 1")
    return _limpo(fonte.replace("__LOGO_ESCURO__", logos["logo-dark"]).replace("__LOGO__", logos["logo-light"])
                  .replace("<head>", "<head>\n" + MARCA_SAIU, 1))


def montar(logos=None):
    logos = logos or _logos()
    fonte, regras = FONTE.read_text(encoding="utf-8"), REGRAS.read_text(encoding="utf-8")
    for marca, vezes in (("/*REGRAS*/", 1), ("__LOGO__", 2), ("__LOGO_ESCURO__", 2), ("<body>", 1)):
        if fonte.count(marca) != vezes:
            raise SystemExit(f"RECUSADO: a fonte tem {fonte.count(marca)} vez(es) {marca}, esperava {vezes}")
    if "</script" in regras.lower():
        raise SystemExit("RECUSADO: regras.js não pode ter </script")
    html = (fonte.replace("/*REGRAS*/", regras.strip()).replace("__LOGO_ESCURO__", logos["logo-dark"])
            .replace("__LOGO__", logos["logo-light"]).replace("<head>", "<head>\n" + MARCA, 1))
    return _limpo(html)


def main():
    for fluxo in (sys.stdout, sys.stderr):
        fluxo.reconfigure(encoding="utf-8", errors="replace")
    logos = _logos()
    for saida, marca, html in ((SAIDA, MARCA, montar(logos)), (SAIDA_SAIU, MARCA_SAIU, montar_saiu(logos))):
        if saida.exists() and marca not in saida.read_text(encoding="utf-8"):
            raise SystemExit(f"RECUSADO: {saida.name} existe e não é uma montagem deste script")
        saida.write_text(html, encoding="utf-8", newline="\n")
        print(f"OK: {saida.name}, {len(html.encode('utf-8')):,} bytes, SHA-256 {hashlib.sha256(saida.read_bytes()).hexdigest()[:16]}…")


if __name__ == "__main__":
    main()
