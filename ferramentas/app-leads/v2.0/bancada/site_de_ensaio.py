"""O site de ensaio da Release 2.1 (30/11/2026; fatia 11.3): uma cópia local do site online, só para ver as
telas novas no navegador.

A costura aprovada (Ricardo, 30/11/2026, read 22:51: "Yes, OK"): a página montada (app/app-leads-v2.html) servida como o
site do Azure a serviria, e cada /api/... passado à API da 2.1 (api/api_leads.py) com um login INVENTADO, escolhido na
partida (--como). Uma base de teste nova, com dados inventados, numa pasta temporária; nunca a base viva. Só 127.0.0.1.
O login de verdade da Microsoft fica para o site de teste (11.5): aqui /.auth/login e /.auth/logout só mostram um aviso.

Uso:  python -I -B site_de_ensaio.py --como ricardo|hebert|colega|fora [--porta 8796] [--sem-convite]
"""
import argparse
import base64
import json
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

V2 = Path(__file__).resolve().parent.parent
for pasta in (V2 / "base", V2 / "api"):
    sys.path.insert(0, str(pasta))
import base_v2 as b  # noqa: E402
import api_leads as api  # noqa: E402

PAGINA = V2 / "app" / "app-leads-v2.html"
FONTES = V2.parent / "fontes"
PESSOAS = {"ricardo": "ricardo.exemplo@zebuembryo.com", "hebert": "hebert.exemplo@zebuembryo.com",
           "colega": "colega.exemplo@zebuembryo.com", "fora": "fora.exemplo@zebuembryo.com"}


def base_inventada(caminho):
    """Uma base de teste com gente e leads inventados: Ricardo (Administrador), Hebert (Vendedor), Colega (Somente
    leitura), um evento com uma lista importada (para "Desfazer") e um contato registrado (para "Corrigir")."""
    con, ricardo = b.criar(caminho, "Ricardo Suarez")
    b.salvar_equipe(con, ricardo, {}, cargos={str(ricardo): "Cargo na empresa"}, emails={str(ricardo): PESSOAS["ricardo"]})
    hebert = b.adicionar_membro(con, ricardo, "Hebert", "vendedor", email=PESSOAS["hebert"])
    b.adicionar_membro(con, ricardo, "Colega Exemplo", "leitura", email=PESSOAS["colega"])
    b.adicionar_membro(con, ricardo, "Vendedor Exemplo", "vendedor", email="vendedor.exemplo@zebuembryo.com")
    expo = b.criar_evento(con, ricardo, "ExpoZebu 2026", "Feira", 2026, [ricardo, hebert])
    ana = b.novo_lead(con, hebert, expo, {"nome": "João Exemplo", "telefone": "+55 34 99111-2222", "empresa": "Fazenda Exemplo"}, hebert)
    b.registrar_contato(con, hebert, ana, {"id": "man-ensaio-1", "data": "2026-11-29T10:00", "canal": "WhatsApp",
                                           "direcao": "enviada", "resumo": "Mandei o catálogo"},
                        etapa="contatado", etapa_vista="nao_contatado")
    b.importar(con, ricardo, expo, [{"nome": f"Exemplo {i}", "telefone": f"+55 34 99000-{i:04d}"} for i in range(1, 6)],
               vendedores={"modo": "um", "vendedor": hebert})
    return con


class Pedido(BaseHTTPRequestHandler):
    def log_message(self, formato, *args):  # só método, caminho e resultado, como o servidor da 2.0
        sys.stdout.write(f"{self.command} {urlsplit(self.path).path} -> {args[1] if len(args) > 1 else ''}\n")

    def _enviar(self, status, corpo, tipo):
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def _api(self, metodo):
        partes = urlsplit(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        cab = {k: v for k, v in self.headers.items()}
        cab["x-ms-client-principal"] = self.server.principal
        status, resposta = api.tratar(self.server.con, {
            "metodo": metodo, "caminho": partes.path, "cabecalhos": cab, "corpo": self.rfile.read(n) if n else b"",
            "consulta": {k: v[0] for k, v in parse_qs(partes.query).items()}})
        self._enviar(status, json.dumps(resposta, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        caminho = urlsplit(self.path).path
        if caminho.startswith("/api/"):
            return self._api("GET")
        if caminho in ("/", "/index.html"):
            return self._enviar(200, PAGINA.read_bytes(), "text/html; charset=utf-8")
        if caminho == "/saiu.html":
            return self._enviar(200, (PAGINA.parent / "saiu.html").read_bytes(), "text/html; charset=utf-8")
        if caminho.startswith("/fontes/") and (FONTES / caminho[8:]).is_file() and caminho.endswith(".woff2"):
            return self._enviar(200, (FONTES / caminho[8:]).read_bytes(), "font/woff2")
        if caminho.startswith("/.auth/"):
            aviso = f"Site de ensaio: aqui seria a tela da Microsoft ({caminho}). Nada foi feito."
            return self._enviar(200, aviso.encode("utf-8"), "text/plain; charset=utf-8")
        self._enviar(404, b"Nao encontrado.", "text/plain")

    def do_POST(self):
        if urlsplit(self.path).path.startswith("/api/"):
            return self._api("POST")
        self._enviar(404, b"Nao encontrado.", "text/plain")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--como", choices=sorted(PESSOAS), required=True)
    ap.add_argument("--porta", type=int, default=8796)
    ap.add_argument("--sem-convite", action="store_true", help="sem o papel equipe do site (a primeira trava)")
    o = ap.parse_args()
    if o.porta == 8770:
        sys.exit("a porta 8770 é só da base viva")
    pasta = Path(tempfile.mkdtemp(prefix="site-de-ensaio-"))
    servidor = HTTPServer(("127.0.0.1", o.porta), Pedido)
    servidor.con = base_inventada(pasta / "base-de-ensaio.sqlite")
    papeis = ["anonymous", "authenticated"] + ([] if o.sem_convite else ["equipe"])
    servidor.principal = base64.b64encode(json.dumps({"identityProvider": "aad", "userId": "inventado",
                                                      "userDetails": PESSOAS[o.como], "userRoles": papeis}).encode()).decode()
    print(f"Site de ensaio em http://127.0.0.1:{o.porta}/ como {PESSOAS[o.como]} (base de teste em {pasta})", flush=True)
    try:
        servidor.serve_forever()
    finally:
        servidor.con.close()


if __name__ == "__main__":
    main()
