"""Bancada do servidor V2.0, costura 2 (25/11/2026).

Cada teste cria uma base V2.0 nova com dados inventados (num arquivo temporário, nunca a base viva) e sobe o servidor
numa porta livre que o sistema escolhe, como a bancada do servidor de hoje: nunca a 8770. A página é uma página de
teste mínima: a do app chega na fatia 4.
  A. portaria: endereço (Host), chave, origem, métodos, CORS, só 127.0.0.1, porta exclusiva, corpo e tipo;
  B. o que é servido: a página mais a chave (e a marca BASE DE TESTE), a política de segurança, as fontes, nada além;
  C. a partida: a 8770 só da base viva, nunca a base de hoje (v1.5.1), Ricardo como Administrador;
  D. a leitura: os dados e o histórico, sem "Amy" nas telas;
  E. as gravações: cada rota chega à regra dela (recusada: nada gravado; aceita: gravado, por "app (Ricardo Suarez)");
     a forma do pedido (campos e tipos) em todas as rotas; um erro inesperado responde e não grava nada;
  F. no fim: o registro do servidor sem dados e a integridade da base.
Uso:  python -I -B testar_servidor.py
Controles negativos:  python -I -B testar_servidor.py --controles  (tira cada proteção; os testes dela têm de falhar)
"""
import base64
import http.client
import io
import json
import zipfile
from xml.sax.saxutils import escape
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

V2 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(V2 / "servidor"))
sys.path.insert(0, str(V2 / "base"))
import base_v2 as b  # noqa: E402
import planilha_xlsx as pz  # noqa: E402
import servidor_v2 as sv  # noqa: E402

ESQUEMA_DE_HOJE = V2.parent.parent / "base-leads" / "schema.sql"
PAGINA = ('<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>Teste</title></head><body>\n'
          '<p>Página de teste</p>\n<script>document.title = "ok";</script>\n</body></html>\n')
FONTE = b"wOF2 fonte de teste"
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def xlsx(linhas, aba="Visitantes", antes=""):
    """Uma planilha .xlsx mínima, inventada: textos em sharedStrings, números como número."""
    textos = sorted({v for linha in linhas for v in linha if isinstance(v, str)})
    pos = {v: i for i, v in enumerate(textos)}
    col = lambda k: chr(65 + k)  # noqa: E731
    cel = lambda r, k, v: (f'<c r="{col(k)}{r}" t="s"><v>{pos[v]}</v></c>' if isinstance(v, str)  # noqa: E731
                           else f'<c r="{col(k)}{r}"><v>{v}</v></c>')
    folha = antes + f'<worksheet xmlns="{NS}"><sheetData>' + "".join(
        f'<row r="{r}">' + "".join(cel(r, k, v) for k, v in enumerate(linha)) + "</row>" for r, linha in enumerate(linhas, 1)) + \
        "</sheetData></worksheet>"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{NS}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                                      f'<sheets><sheet name="{aba}" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                                 '<Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{NS}">' + "".join(f"<si><t>{escape(v)}</t></si>" for v in textos) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml", folha)
    return buf.getvalue()


b64 = lambda dados: base64.b64encode(dados).decode()  # noqa: E731
PLANILHA = [["NOME", "CELULAR", "CABECAS"], ["Lead Exemplo 21", "+57 300 000 0021", 350]]


def setUpModule():
    global PASTA
    PASTA = Path(tempfile.mkdtemp(prefix="v2-servidor-"))
    app = PASTA / "app"
    (app / "fontes").mkdir(parents=True)
    (app / sv.ARQUIVO_APP).write_text(PAGINA, encoding="utf-8")
    (app / "fontes" / "teste-400.woff2").write_bytes(FONTE)
    (app / "fontes" / "LEIA-ME.md").write_text("não servido", encoding="utf-8")


def tearDownModule():
    shutil.rmtree(PASTA, ignore_errors=True)


class ComServidor(unittest.TestCase):
    """Uma base com Ricardo (Administrador), Hebert (Vendedor), Célia (Somente leitura), o ExpoZebu 2026 com os dois
    vendedores, Ana (de Hebert) e Bia (de Ricardo) no evento, Carla (pessoal de Hebert) e Duda (pessoal de Ricardo),
    e um lead "Para conferir" que parece Ana. O servidor sobe numa porta que o sistema escolhe."""

    def setUp(self):
        self.banco = Path(tempfile.mkdtemp(dir=PASTA)) / "teste-v2.sqlite"
        con, r = b.criar(self.banco, "Ricardo Suarez")
        self.ricardo = r
        self.hebert = b.adicionar_membro(con, r, "Hebert", "vendedor")
        self.celia = b.adicionar_membro(con, r, "Célia", "leitura")
        self.expo = b.criar_evento(con, r, "ExpoZebu 2026", "Feira", 2026, [r, self.hebert])
        self.ana = b.novo_lead(con, self.hebert, self.expo, {"nome": "Ana Teste", "telefone": "+55 34 99111-2222"})
        self.bia = b.novo_lead(con, r, self.expo, {"nome": "Bia Teste", "telefone": "+55 34 99333-4444"}, r)
        self.carla = b.novo_lead(con, self.hebert, None, {"nome": "Carla Teste", "telefone": "+55 34 99777-8888"})
        self.duda = b.novo_lead(con, r, None, {"nome": "Duda Teste", "telefone": "+55 34 99666-5555"})
        self.retido = b.lead_para_conferir(con, r, self.expo, {"nome": "Ana Teste", "telefone": "+55 34 98888-0000"}, self.ana)
        con.close()
        self.saida = io.StringIO()
        self.srv = sv.Servidor(self.banco, PASTA / "app", 0, saida=self.saida)
        self.porta = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.leitor = sqlite3.connect(f"file:{self.banco.as_posix()}?mode=ro", uri=True)
        self.addCleanup(self.leitor.close)

    def pedir(self, metodo, caminho, corpo=None, host=None, chave=True, cab=None, tipo="application/json", cru=None):
        c = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=20)
        h = {"Host": f"127.0.0.1:{self.porta}" if host is None else host}
        if chave:
            h["X-Chave-Local"] = self.srv.chave if chave is True else chave
        dados = cru if cru is not None else (json.dumps(corpo, ensure_ascii=False).encode("utf-8") if corpo is not None else None)
        if dados is not None:
            h["Content-Type"] = tipo
        h.update(cab or {})
        try:
            c.request(metodo, caminho, body=dados, headers=h)
            r = c.getresponse()
            corpo_r = r.read()
            hs = {k.lower(): v for k, v in r.getheaders()}
        finally:
            c.close()
        j = json.loads(corpo_r) if hs.get("content-type", "").startswith("application/json") else None
        return r.status, hs, corpo_r, j

    def arquivado(self):
        con = b.conectar(self.banco)
        b.arquivar_evento(con, self.ricardo, self.expo)
        con.close()
        return {"evento": self.expo}

    def n_alteracoes(self):
        return self.leitor.execute("SELECT count(*) FROM alteracoes").fetchone()[0]

    def etapa(self, lead):
        return self.leitor.execute("SELECT etapa FROM leads WHERE id = ?", (lead,)).fetchone()[0]


class Portaria(ComServidor):
    """A. Como hoje (Auditorias 02 e 03)."""

    def test_com_endereco_chave_e_origem_certos_os_dados_chegam(self):
        st, _, _, j = self.pedir("GET", "/api/dados", cab={"Origin": f"http://127.0.0.1:{self.porta}",
                                                            "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(st, 200)
        self.assertEqual(len(j["leads"]), 5)

    def test_sem_chave_ou_com_chave_errada_e_recusado(self):
        for chave in (False, "x" * 43, self.srv.chave[:-1]):
            with self.subTest(chave=chave):
                self.assertEqual(self.pedir("GET", "/api/dados", chave=chave)[0], 403)
        self.assertEqual(self.pedir("POST", "/api/etapa", {"lead": self.bia, "etapa": "contatado", "etapa_vista": "nao_contatado"},
                                    chave=False)[0], 403)
        self.assertEqual(self.etapa(self.bia), "nao_contatado")

    def test_host_de_fora_e_recusado(self):
        for host in ("evil.example", "127.0.0.1", f"127.0.0.1:{self.porta + 1}", f"evil.example:{self.porta}", ""):
            with self.subTest(host=host):
                self.assertEqual(self.pedir("GET", "/api/dados", host=host)[0], 421)
                self.assertEqual(self.pedir("POST", "/api/etapa", {"lead": self.bia, "etapa": "contatado",
                                                                   "etapa_vista": "nao_contatado"}, host=host)[0], 421)
        self.assertEqual(self.pedir("GET", "/api/versao", host=f"localhost:{self.porta}")[0], 200)
        self.assertEqual(self.etapa(self.bia), "nao_contatado")

    def test_pedido_de_outro_site_e_recusado(self):
        for cab, esperado in (({"Origin": "http://evil.example"}, 403), ({"Origin": "null"}, 403),
                              ({"Origin": f"http://127.0.0.1:{self.porta + 1}"}, 403), ({"Sec-Fetch-Site": "cross-site"}, 403),
                              ({"Sec-Fetch-Site": "same-site"}, 403), ({"Sec-Fetch-Site": "none"}, 403),
                              ({"Origin": f"http://localhost:{self.porta}"}, 200), ({"Sec-Fetch-Site": "same-origin"}, 200)):
            with self.subTest(cab=cab):
                self.assertEqual(self.pedir("GET", "/api/versao", cab=cab)[0], esperado)

    def test_outros_metodos_recusados_sem_liberar_cors(self):
        for metodo in ("OPTIONS", "PUT", "DELETE", "PATCH"):
            with self.subTest(metodo=metodo):
                st, hs, _, _ = self.pedir(metodo, "/api/dados")
                self.assertGreaterEqual(st, 400)
                self.assertFalse([k for k in hs if k.startswith("access-control")])

    def test_so_127_0_0_1_e_porta_exclusiva(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")
        externos = [ip for ip in socket.gethostbyname_ex(socket.gethostname())[2] if not ip.startswith("127.")]
        for ip in externos:
            with self.subTest(ip=ip), self.assertRaises(OSError):
                socket.create_connection((ip, self.porta), timeout=2).close()
        s2 = socket.socket()
        try:
            s2.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # o jeito de um programa hostil dividir a porta
            with self.assertRaises(OSError):
                s2.bind(("127.0.0.1", self.porta))
        finally:
            s2.close()

    def test_forma_do_envio(self):
        corpo = {"lead": self.bia, "etapa": "contatado", "etapa_vista": "nao_contatado"}
        self.assertEqual(self.pedir("POST", "/api/etapa", corpo, tipo="text/plain")[0], 415)
        self.assertEqual(self.pedir("POST", "/api/etapa", cru=b"{nao e json")[0], 400)
        self.assertEqual(self.pedir("POST", "/api/etapa", cru=b"[" * 100000)[0], 400)  # fundo demais para o leitor de JSON
        with socket.create_connection(("127.0.0.1", self.porta), timeout=20) as s:  # o tamanho dito, sem mandar o corpo
            s.sendall(f"POST /api/etapa HTTP/1.1\r\nHost: 127.0.0.1:{self.porta}\r\nX-Chave-Local: {self.srv.chave}\r\n"
                      f"Content-Type: application/json\r\nContent-Length: {sv.LIMITE_CORPO + 1}\r\n\r\n".encode())
            self.assertTrue(s.makefile("rb").readline().startswith(b"HTTP/1.1 413"))
        self.assertEqual(self.pedir("POST", "/api/nada", corpo)[0], 404)
        self.assertEqual(self.etapa(self.bia), "nao_contatado")
        self.assertEqual(self.pedir("POST", "/api/etapa", corpo)[0], 200)  # o mesmo pedido, bem feito, entra


class OQueEServido(ComServidor):
    """B."""

    def test_a_pagina_e_a_do_app_mais_a_chave_e_a_marca_de_teste(self):
        st, hs, corpo, _ = self.pedir("GET", "/", chave=False)
        injetada = sv.linha_injetada(self.srv.chave, self.banco.name)
        self.assertEqual(st, 200)
        self.assertEqual(corpo.decode("utf-8"), PAGINA.replace("<body>", "<body>" + injetada))
        self.assertIn(f'<meta name="chave-local" content="{self.srv.chave}">', injetada)
        self.assertIn('id="aviso-base-teste"', injetada)
        self.assertEqual(hs["x-base-de-leads"], sv.impressao_da_base(self.banco))

    def test_politica_de_seguranca(self):
        csp = self.pedir("GET", "/", chave=False)[1]["content-security-policy"]
        scripts = csp.split("script-src ")[1].split(";")[0].split()
        self.assertEqual(len(scripts), 1)
        self.assertTrue(scripts[0].startswith("'sha256-"))
        for parte in ("default-src 'none'", "connect-src 'self'", "frame-ancestors 'none'", "form-action 'none'"):
            self.assertIn(parte, csp)

    def test_fontes_e_nada_mais(self):
        st, hs, corpo, _ = self.pedir("GET", "/fontes/teste-400.woff2", chave=False)
        self.assertEqual((st, corpo, hs["content-type"]), (200, FONTE, "font/woff2"))
        for caminho in ("/fontes/LEIA-ME.md", "/fontes/../app-leads-v2.html", "/fontes/%2e%2e/app-leads-v2.html",
                        "/app-leads-v2.html", "/servidor_v2.py", "/../base/schema_v2.sql", "/" + self.banco.name,
                        "/api/alteracoes", "/conexao-local.js"):
            with self.subTest(caminho=caminho):
                self.assertEqual(self.pedir("GET", caminho, chave=False)[0], 404)


class Partida(unittest.TestCase):
    """C. O que o servidor se recusa a servir."""

    def nova(self, administrador="Ricardo Suarez"):
        banco = Path(tempfile.mkdtemp(dir=PASTA)) / "teste-v2.sqlite"
        b.criar(banco, administrador)[0].close()
        return banco

    def test_a_porta_8770_e_so_da_base_viva(self):
        # sem a página: se a regra da porta falhar, o erro vem da página, ANTES de abrir a porta (nunca abre a 8770)
        with self.assertRaisesRegex(ValueError, "8770"):
            sv.Servidor(self.nova(), PASTA / "sem-app", 8770, saida=io.StringIO())

    def test_a_base_de_hoje_nunca_e_servida(self):
        banco = Path(tempfile.mkdtemp(dir=PASTA)) / "base-de-hoje.sqlite"
        con = sqlite3.connect(banco)
        con.executescript(ESQUEMA_DE_HOJE.read_text(encoding="utf-8"))
        con.close()
        with self.assertRaisesRegex(ValueError, "não é uma base V2.0"):
            sv.Servidor(banco, PASTA / "app", 0, saida=io.StringIO())

    def test_sem_ricardo_como_administrador_nao_sobe(self):
        with self.assertRaisesRegex(ValueError, "Ricardo Suarez"):
            sv.Servidor(self.nova("Outra Pessoa"), PASTA / "app", 0, saida=io.StringIO())

    def test_pagina_com_script_antes_do_body_nao_sobe(self):
        app = Path(tempfile.mkdtemp(dir=PASTA))
        (app / sv.ARQUIVO_APP).write_text("<html><head><script>x()</script></head><body></body></html>", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "body"):
            sv.Servidor(self.nova(), app, 0, saida=io.StringIO())


class Leitura(ComServidor):
    """D."""

    def test_os_dados_que_a_pagina_recebe(self):
        with b.escrita(b.conectar(self.banco), "lote (Amy)") as con:  # como o lote diário grava (fatia 7)
            con.execute("INSERT INTO interacoes (id, lead_id, data, canal, direcao, resumo, registrado_por) "
                        "VALUES ('wa-1', ?, '2026-11-24T10:00', 'WhatsApp', 'recebida', 'Respondeu', 'Amy')", (self.ana,))
        con.close()
        st, _, corpo, d = self.pedir("GET", "/api/dados")
        self.assertEqual(st, 200)
        self.assertEqual(d["eu"], {"id": self.ricardo, "nome": "Ricardo Suarez", "papel": "administrador", "cargo": ""})
        leads = {lead["id"]: lead for lead in d["leads"]}
        self.assertEqual(set(leads), {self.ana, self.bia, self.carla, self.duda, self.retido})
        self.assertEqual((leads[self.ana]["vendedor_id"], leads[self.retido]["vendedor_id"]), (self.hebert, None))
        self.assertEqual([c["por"] for c in d["interacoes"]], ["Ricardo Suarez"])
        self.assertNotIn(b"Amy", corpo)
        self.assertEqual([e["nome"] for e in d["eventos"]], ["ExpoZebu 2026"])
        self.assertEqual(d["eventos"][0]["vendedores"], [self.ricardo, self.hebert])

    def test_historico_de_um_lead(self):
        st, _, _, j = self.pedir("GET", f"/api/historico?lead={self.carla}")
        self.assertEqual((st, j["historico"][0]["texto"]), (200, "Cadastrado à mão por Hebert"))
        self.assertEqual(self.pedir("GET", "/api/historico?lead=L999")[0], 422)
        for consulta in ("", "?id=L001", f"?lead={self.ana}&lead={self.bia}", f"?lead={self.ana}&x=1"):
            with self.subTest(consulta=consulta):
                self.assertEqual(self.pedir("GET", "/api/historico" + consulta)[0], 400)
        self.assertEqual(self.pedir("GET", "/api/dados?x=1")[0], 400)

    def test_quem_e_a_pessoa_para_o_novo_lead(self):
        st, _, _, j = self.pedir("GET", "/api/pessoa?telefone=%2B55%2034%2099111-2222")
        self.assertEqual((st, j["pessoa"]["vendedor"], j["pessoa"]["leads"][0]["lead"]), (200, "Hebert", self.ana))
        self.assertIsNone(self.pedir("GET", "/api/pessoa?email=ninguem%40exemplo.com")[3]["pessoa"])
        for consulta in ("", "?lead=L001", "?telefone=1&telefone=2", "?telefone=1&x=2"):
            with self.subTest(consulta=consulta):
                self.assertEqual(self.pedir("GET", "/api/pessoa" + consulta)[0], 400)
        self.assertNotIn("99111", self.saida.getvalue())  # a consulta não vai para o registro do servidor

    def test_gravacao_de_fora_muda_a_versao(self):
        v0 = self.pedir("GET", "/api/versao")[3]["versao"]
        self.assertEqual(self.pedir("GET", "/api/versao")[3]["versao"], v0)
        con = b.conectar(self.banco)
        b.mudar_etapa(con, self.hebert, self.ana, "contatado", "nao_contatado")  # como o lote diário ou outra janela
        con.close()
        self.assertNotEqual(self.pedir("GET", "/api/versao")[3]["versao"], v0)


# E. Cada rota: um pedido que a regra recusa (nada gravado) e o mesmo pedido, só com o detalhe certo, aceito.
def _contato(i="man-1"):
    return {"id": i, "data": "2026-11-25T10:00", "canal": "WhatsApp", "direcao": "enviada", "resumo": "Primeira mensagem"}


def _da_base(t, f):
    con = b.conectar(t.banco)
    try:
        return f(con)
    finally:
        con.close()


def _configurar(t, vendedores):
    return {"evento": t.expo, "nome": "ExpoZebu 2026", "tipo": "Feira", "situacao": "Ativo", "local": "Uberaba, MG",
            "inicio": "", "fim": "", "vendedores": vendedores, "passar": {}, "destino": {}, "campos": [],
            "etapas": _da_base(t, lambda con: b.etapas_do_evento(con, t.expo)), "dinheiro": {"receita": 100}}


def _padroes(t, prazos):
    return {"etapas": _da_base(t, lambda con: b.etapas_do_evento(con, None)), "destino": {}, "prazos": prazos,
            "canais": _da_base(t, lambda con: b.dados(con, t.ricardo)["canais"])}


CASOS = {
    "/api/registrar": (lambda t: {"lead": t.ana, "contato": _contato(), "etapa": "contatado", "etapa_vista": "nao_contatado"},
                       lambda t: {"lead": t.bia, "contato": _contato(), "etapa": "contatado", "etapa_vista": "nao_contatado"}),
    "/api/etapa": (lambda t: {"lead": t.ana, "etapa": "contatado", "etapa_vista": "nao_contatado"},
                   lambda t: {"lead": t.bia, "etapa": "contatado", "etapa_vista": "nao_contatado"}),
    "/api/lead/novo": (lambda t: {"evento": None, "campos": {"nome": "Eva", "telefone": "+57 300 123 4567"}, "vendedor": t.hebert,
                                  "etapa": "nao_contatado", "entrada": None},
                       lambda t: {"evento": t.expo, "campos": {"nome": "Eva", "telefone": "+57 300 123 4567"}, "vendedor": t.hebert,
                                  "etapa": "contatado", "entrada": "2026-11-20"}),
    "/api/lead/levar": (lambda t: {"lead": t.ana, "evento": t.expo}, lambda t: {"lead": t.duda, "evento": t.expo}),
    "/api/lead/passar": (lambda t: {"lead": t.ana, "para": t.celia}, lambda t: {"lead": t.ana, "para": t.ricardo}),
    "/api/lead/conferir": (lambda t: {"lead": t.ana, "decisao": "diferente", "vendedor": t.ricardo},
                           lambda t: {"lead": t.retido, "decisao": "diferente", "vendedor": t.ricardo}),
    "/api/importar": (lambda t: {"evento": t.expo, "linhas": [{"nome": "Fábio", "telefone": "+57 300 765 4321"}],
                                 "vendedores": {"modo": "um", "vendedor": t.celia}, "etapa": "nao_contatado",
                                 "repetidos": "deixar", "sem_telefone": "importar", "simular": False, "campos_novos": None},
                      lambda t: {"evento": t.expo, "linhas": [{"nome": "Fábio", "telefone": "+57 300 765 4321"}],
                                 "vendedores": {"modo": "um", "vendedor": t.hebert}, "etapa": "nao_contatado",
                                 "repetidos": "deixar", "sem_telefone": "importar", "simular": False, "campos_novos": None}),
    "/api/planilha": (lambda t: {"nome": "lista.csv", "conteudo": b64(xlsx(PLANILHA))},
                      lambda t: {"nome": "lista.xlsx", "conteudo": b64(xlsx(PLANILHA))}),
    "/api/evento/planilha": (lambda t: {"nome": "ExpoZebu 2026", "linhas": [{"nome": "Gil", "telefone": "+55 34 91234-0000"}],
                                        "campos_novos": [], "simular": False, "vendedores": {"modo": "um", "vendedor": t.ricardo},
                                        "do_evento": [t.ricardo], "mesmo_assim": False},
                             lambda t: {"nome": "Megaleite 2027", "linhas": [{"nome": "Gil", "telefone": "+55 34 91234-0000"}],
                                        "campos_novos": [], "simular": False, "vendedores": {"modo": "um", "vendedor": t.ricardo},
                                        "do_evento": [t.ricardo], "mesmo_assim": False}),
    "/api/evento/novo": (lambda t: {"nome": "Leilão", "tipo": "Outro", "ano": 2026, "vendedores": [t.celia]},
                         lambda t: {"nome": "Leilão", "tipo": "Outro", "ano": 2026, "vendedores": [t.hebert]}),
    "/api/evento/configurar": (lambda t: _configurar(t, [t.ricardo, t.celia]), lambda t: _configurar(t, [t.ricardo, t.hebert])),
    "/api/configuracoes": (lambda t: _padroes(t, {"atencaoDias": 9, "atrasoDias": 3}),
                           lambda t: _padroes(t, {"atencaoDias": 4, "atrasoDias": 9})),
    "/api/equipe/papeis": (lambda t: {"papeis": {str(t.ricardo): "vendedor"}, "cargos": {}},
                           lambda t: {"papeis": {str(t.celia): "vendedor"}, "cargos": {str(t.celia): "Cargo Exemplo"}}),
    "/api/evento/arquivar": (lambda t: {"evento": 999}, lambda t: {"evento": t.expo}),
    "/api/evento/restaurar": (lambda t: {"evento": 999}, lambda t: t.arquivado()),
    "/api/equipe/novo": (lambda t: {"nome": "Vendedor Exemplo", "papel": "chefe"},
                         lambda t: {"nome": "Vendedor Exemplo", "papel": "vendedor"}),
    "/api/equipe/sair": (lambda t: {"membro": t.hebert, "para": t.celia}, lambda t: {"membro": t.hebert, "para": t.ricardo}),
}
# Um valor do tipo errado para cada tipo (o servidor recusa antes de chamar a base)
ERRADOS = {"texto": [5, None, ["L001"]], "texto?": [5, ["L001"]], "id": ["1", True, None, 1.5, 0, -1, 2**31], "id?": ["1", True, 1.5, 0, 2**63],
           "objeto": [[], "x", None], "lista": [{}, "x", None], "lista?": [{}, "x"], "sim_nao": ["sim", 1, None]}


class Gravacoes(ComServidor):
    """E."""

    def caso(self, rota):
        ruim, bom = CASOS[rota]
        a0 = self.n_alteracoes()
        st, _, _, j = self.pedir("POST", rota, ruim(self))
        self.assertEqual(st, 422, j)
        self.assertTrue(j["erro"].startswith("Nada foi gravado: "), j)
        self.assertEqual(self.n_alteracoes(), a0, "a recusa gravou algo")
        st, _, _, j = self.pedir("POST", rota, bom(self))
        self.assertEqual(st, 200, j)
        if rota == "/api/planilha":  # só lê
            self.assertEqual(self.n_alteracoes(), a0)
            return j["resultado"]
        novas = self.leitor.execute("SELECT DISTINCT autor FROM alteracoes WHERE n > ?", (a0,)).fetchall()
        self.assertEqual(novas, [("app (Ricardo Suarez)",)])
        return j["resultado"]

    def test_toda_rota_tem_um_caso(self):
        self.assertEqual(set(CASOS), set(sv.ROTAS_POST))

    def test_a_simulacao_da_importacao_nao_grava(self):
        corpo = {**CASOS["/api/importar"][1](self), "simular": True}
        a0 = self.n_alteracoes()
        st, _, _, j = self.pedir("POST", "/api/importar", corpo)
        self.assertEqual((st, j["resultado"]["novos"], self.n_alteracoes()), (200, 1, a0))

    def test_todas_as_rotas_conferem_os_campos_e_os_tipos(self):
        pedidos = []
        for rota, (_, tipos) in sv.ROTAS_POST.items():
            bom = CASOS[rota][1](self)
            pedidos += [(rota, {k: v for k, v in bom.items() if k != chave}) for chave in bom]
            pedidos += [(rota, {**bom, "extra": 1}), (rota, [bom]), (rota, "x")]
            pedidos += [(rota, {**bom, k: errado}) for k, t in tipos.items() for errado in ERRADOS[t]]
        a0 = self.n_alteracoes()  # depois de montar os pedidos: o de restaurar arquiva o evento antes
        for rota, corpo in pedidos:
            with self.subTest(rota=rota, corpo=corpo):
                self.assertEqual(self.pedir("POST", rota, corpo)[0], 400)
        self.assertEqual(self.n_alteracoes(), a0)

    def test_ler_uma_planilha(self):
        st, _, _, j = self.pedir("POST", "/api/planilha", {"nome": "Lista.XLSX", "conteudo": b64(xlsx(PLANILHA))})
        self.assertEqual((st, j["resultado"]), (200, [{"nome": "Visitantes", "linhas": [
            ["NOME", "CELULAR", "CABECAS"], ["Lead Exemplo 21", "+57 300 000 0021", "350"]]}]))

    def test_planilha_que_o_app_nao_le(self):
        a0 = self.n_alteracoes()
        bomba = xlsx(PLANILHA, antes='<!DOCTYPE w [<!ENTITY a "aaaaaaaaaa">]>')
        for nome, conteudo in (("x.xlsx", b64(b"nao e um zip")), ("x.xlsx", b64(bomba)), ("x.xlsx", "@@@")):
            with self.subTest(conteudo=conteudo[:20]):
                st, _, _, j = self.pedir("POST", "/api/planilha", {"nome": nome, "conteudo": conteudo})
                self.assertEqual(st, 422, j)
        limite = pz.LIMITE_DESCOMPACTADO
        pz.LIMITE_DESCOMPACTADO = 100
        self.addCleanup(setattr, pz, "LIMITE_DESCOMPACTADO", limite)
        st, _, _, j = self.pedir("POST", "/api/planilha", {"nome": "x.xlsx", "conteudo": b64(xlsx(PLANILHA))})
        self.assertEqual((st, j["erro"]), (422, "Nada foi gravado: a planilha é grande demais."))
        self.assertEqual(self.n_alteracoes(), a0)

    def test_copia_de_seguranca_antes_de_importar(self):
        pasta, n0 = self.banco.parent / sv.PASTA_COPIAS, self.leitor.execute("SELECT count(*) FROM leads").fetchone()[0]
        corpo = {**CASOS["/api/importar"][1](self), "simular": True}
        self.assertEqual(self.pedir("POST", "/api/importar", corpo)[0], 200)
        self.assertFalse(pasta.exists() and any(pasta.iterdir()))
        self.assertEqual(self.pedir("POST", "/api/importar", {**corpo, "simular": False})[0], 200)
        copias = list(pasta.iterdir())
        self.assertEqual(len(copias), 1)
        copia = sqlite3.connect(copias[0])
        self.addCleanup(copia.close)
        self.assertEqual(copia.execute("SELECT count(*) FROM leads").fetchone()[0], n0)
        self.assertEqual(self.leitor.execute("SELECT count(*) FROM leads").fetchone()[0], n0 + 1)

    def test_erro_inesperado_responde_e_nada_e_gravado(self):
        def quebra(con, quem, lead, etapa, etapa_vista):
            with b.escrita(con, "app (Ricardo Suarez)"):
                con.execute("UPDATE leads SET etapa = ? WHERE id = ?", (etapa, lead))
                raise TypeError("um erro no meio da gravação")
        original = sv.ROTAS_POST["/api/etapa"]
        sv.ROTAS_POST["/api/etapa"] = (quebra, original[1])
        self.addCleanup(sv.ROTAS_POST.__setitem__, "/api/etapa", original)
        st, _, _, j = self.pedir("POST", "/api/etapa", CASOS["/api/etapa"][1](self))
        self.assertEqual((st, j["codigo"]), (500, "internal"))
        self.assertEqual(self.etapa(self.bia), "nao_contatado")
        self.assertIn("erro interno TypeError", self.saida.getvalue())
        self.assertNotIn("no meio da gravação", self.saida.getvalue())

    def test_o_registro_do_servidor_nao_tem_dados_e_a_base_esta_integra(self):
        for rota in ("/api/registrar", "/api/lead/novo", "/api/importar"):
            self.caso(rota)
        self.pedir("GET", "/api/dados")
        self.pedir("GET", f"/api/historico?lead={self.ana}")
        registro = self.saida.getvalue()
        self.assertIn("POST /api/registrar 200", registro)
        for dado in ("Ana", "Eva", "Fábio", "99111", "3001234567", "Primeira mensagem", self.ana, "WhatsApp"):
            self.assertNotIn(dado, registro)
        self.assertEqual(self.leitor.execute("PRAGMA quick_check").fetchone()[0], "ok")
        self.assertEqual(self.leitor.execute("PRAGMA foreign_key_check").fetchall(), [])


for _rota in CASOS:  # um teste por rota, com o nome dela
    setattr(Gravacoes, "test_rota" + _rota.replace("/api", "").replace("/", "_"),
            lambda self, rota=_rota: self.caso(rota))


# Controles negativos: cada proteção é tirada e os testes dela TÊM de falhar.
CONTROLES = {
    "o endereço (Host)": (sv.Pedido, "_host_ok", lambda self: True, {"test_host_de_fora_e_recusado"}),
    "a chave e a origem": (sv.Pedido, "_da_propria_pagina", lambda self: True, {
        "test_sem_chave_ou_com_chave_errada_e_recusado", "test_pedido_de_outro_site_e_recusado"}),
    "os campos e os tipos do pedido": (sv, "_tipo_ok", lambda v, t: True, {"test_todas_as_rotas_conferem_os_campos_e_os_tipos"}),
    "a porta 8770 só da base viva": (sv, "PORTA_OFICIAL", -1, {"test_a_porta_8770_e_so_da_base_viva"}),
    "nunca a base de hoje": (sv, "TABELAS", {"leads"}, {"test_a_base_de_hoje_nunca_e_servida"}),
    "Ricardo como Administrador": (sv, "QUEM", "Outra Pessoa", {"test_sem_ricardo_como_administrador_nao_sobe",
                                                                "test_rota_registrar"}),
    "a cópia de segurança antes de importar": (sv.Servidor, "_copia_de_seguranca", lambda self: None, {
        "test_copia_de_seguranca_antes_de_importar"}),
    "nenhum DOCTYPE na planilha": (pz, "_parte", lambda z, nome: z.read(nome), {"test_planilha_que_o_app_nao_le"}),
    "a chave antes do script da página": (sv.Servidor, "_carregar_app", lambda self, pasta, fontes: (
        setattr(self, "pagina", b""), setattr(self, "csp", ""), setattr(self, "fontes", {})),
        {"test_pagina_com_script_antes_do_body_nao_sobe", "test_a_pagina_e_a_do_app_mais_a_chave_e_a_marca_de_teste"}),
}


def rodar_controles():
    tudo_certo = True
    for nome, (dono, atributo, sem_regra, esperados) in CONTROLES.items():
        original = getattr(dono, atributo)
        setattr(dono, atributo, sem_regra)
        try:
            testes = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
            res = unittest.TextTestRunner(stream=io.StringIO()).run(testes)
        finally:
            setattr(dono, atributo, original)
        falharam = {getattr(t, "test_case", t)._testMethodName for t, _ in res.failures + res.errors}  # um subTest: o teste dele
        nao = esperados - falharam
        print(f"Sem a proteção {nome}: {len(falharam)} teste(s) falham" +
              (f". NÃO falharam, e deviam: {', '.join(sorted(nao))}" if nao else ", todos os dela."))
        tudo_certo &= not nao
    print("Controles negativos: OK" if tudo_certo else "Controles negativos: FALHOU")
    return tudo_certo


if __name__ == "__main__":
    for fluxo in (sys.stdout, sys.stderr):
        fluxo.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--controles"]:
        setUpModule()
        try:
            sys.exit(0 if rodar_controles() else 1)
        finally:
            tearDownModule()
    unittest.main()
