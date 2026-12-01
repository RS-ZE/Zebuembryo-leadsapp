"""Bancada da API da Release 2.1 (30/11/2026; fatia 11.2).

A costura aprovada (Ricardo, 30/11/2026, read 22:13: "Yes, OK"): cada pedido à API, com logins inventados (o cabeçalho
x-ms-client-principal que o Azure manda), numa base de teste: quem chamou, as duas travas (o convite do site e o e-mail
na Equipe), cada rota com quem chamou, as recusas com o motivo e a rota escondida do lote (só a conta configurada). O
login da Microsoft e as configurações do site ficam para o site de teste (11.5).

Uso:  python -I -B testar_api.py [--pg] [--controles]     (--pg: no PostgreSQL de ensaio, como testar_base.py)
"""
import base64
import io
import json
import sys
import unittest
from pathlib import Path

AQUI = Path(__file__).resolve().parent
for pasta in (AQUI, AQUI.parent / "base", AQUI.parent / "api"):
    sys.path.insert(0, str(pasta))
import testar_base as tb  # noqa: E402  o destino de cada teste (SQLite na memória, ou um esquema no PostgreSQL)
import base_v2 as b  # noqa: E402
import api_leads as api  # noqa: E402

RICARDO, HEBERT = "ricardo@zebuembryo.com", "hebert@zebuembryo.com"
CONVIDADO = ("anonymous", "authenticated", "equipe")


def principal(email, papeis=CONVIDADO):
    dados = {"identityProvider": "aad", "userId": "id-inventado", "userDetails": email, "userRoles": list(papeis)}
    return base64.b64encode(json.dumps(dados).encode("utf-8")).decode("ascii")


class Api(unittest.TestCase):
    def setUp(self):
        self.con, self.ricardo = b.criar(tb.destino(self), "Ricardo Suarez")
        self.addCleanup(self.con.close)
        b.salvar_equipe(self.con, self.ricardo, {}, emails={str(self.ricardo): RICARDO})
        self.hebert = b.adicionar_membro(self.con, self.ricardo, "Hebert", "vendedor", email=HEBERT)
        self.expo = b.criar_evento(self.con, self.ricardo, "ExpoZebu 2026", "Feira", 2026, [self.ricardo, self.hebert])

    def pedir(self, metodo, caminho, corpo=None, email=RICARDO, consulta=None, papeis=CONVIDADO, tipo="application/json"):
        cab = {} if email is None else {"X-MS-CLIENT-PRINCIPAL": principal(email, papeis)}
        if corpo is not None:
            cab["Content-Type"] = tipo
        dados = corpo if isinstance(corpo, bytes) else b"" if corpo is None else json.dumps(corpo).encode("utf-8")
        return api.tratar(self.con, {"metodo": metodo, "caminho": caminho, "consulta": consulta or {},
                                     "cabecalhos": cab, "corpo": dados})

    def novo_lead(self, email=HEBERT):
        return self.pedir("POST", "/api/lead/novo", {"evento": self.expo, "campos": {"nome": "Ana", "telefone": "+55 34 99111-2222"},
                                                     "vendedor": None, "etapa": "nao_contatado", "entrada": None}, email)


class AsDuasTravas(Api):
    def test_sem_login_e_401(self):
        status, r = self.pedir("GET", "/api/eu", email=None)
        self.assertEqual((status, r["codigo"]), (401, "nao_entrou"))

    def test_sem_o_convite_do_site_e_sem_acesso(self):
        status, r = self.pedir("GET", "/api/eu", papeis=("anonymous", "authenticated"))
        self.assertEqual((status, r["codigo"]), (403, "sem_acesso"))

    def test_fora_da_equipe_e_sem_acesso_com_o_email(self):
        status, r = self.pedir("GET", "/api/eu", email="colega@zebuembryo.com")
        self.assertEqual((status, r["codigo"], r["email"]), (403, "sem_acesso", "colega@zebuembryo.com"))

    def test_quem_sai_da_equipe_perde_o_acesso_no_proximo_pedido(self):
        self.assertEqual(self.pedir("GET", "/api/eu", email=HEBERT)[0], 200)
        b.sair_da_equipe(self.con, self.ricardo, self.hebert)
        self.assertEqual(self.pedir("GET", "/api/eu", email=HEBERT)[0], 403)


class ComQuemChamou(Api):
    def test_cada_acesso_fica_na_equipe(self):
        self.pedir("GET", "/api/eu", email=HEBERT)
        self.assertIsNotNone(b._membro_com_acesso(self.con, self.hebert)["ultimo_acesso"])

    def test_eu_e_quem_entrou(self):
        status, r = self.pedir("GET", "/api/eu", email="Hebert@Zebuembryo.com")
        self.assertEqual((status, r["nome"], r["papel"]), (200, "Hebert", "vendedor"))

    def test_cada_gravacao_e_de_quem_chamou(self):
        status, r = self.novo_lead()
        self.assertEqual(status, 200, r)
        lead = r["resultado"]
        self.assertEqual(b.vendedor_do_lead(self.con, lead), self.hebert)
        status, h = self.pedir("GET", "/api/historico", consulta={"lead": lead}, email=HEBERT)
        self.assertEqual(h["historico"][0]["texto"], "Cadastrado à mão por Hebert")

    def test_a_regra_da_base_recusa_com_o_motivo(self):
        status, r = self.pedir("POST", "/api/evento/arquivar", {"evento": self.expo}, email=HEBERT)
        self.assertEqual(status, 422)
        self.assertIn("Administrador", r["erro"])

    def test_os_dados_sao_os_de_quem_chamou(self):
        self.novo_lead()
        status, r = self.pedir("GET", "/api/dados", email=HEBERT)
        self.assertEqual(status, 200)
        self.assertEqual([l["nome"] for l in r["leads"]], ["Ana"])

    def test_a_versao_muda_quando_alguem_grava(self):
        """A página de cada um pergunta a versão de tempos em tempos e busca de novo só quando outra pessoa gravou."""
        status, v1 = self.pedir("GET", "/api/versao", email=HEBERT)
        self.assertEqual(status, 200)
        self.assertEqual(self.pedir("GET", "/api/dados", email=HEBERT)[1]["versao"], v1["versao"])
        self.novo_lead()
        self.assertNotEqual(self.pedir("GET", "/api/versao")[1]["versao"], v1["versao"])

    def test_as_rotas_novas_da_21(self):
        lead = self.novo_lead()[1]["resultado"]
        status, r = self.pedir("POST", "/api/lead/editar", {"lead": lead, "campos": {"empresa": "Fazenda Boa"}}, email=HEBERT)
        self.assertEqual((status, r["resultado"]), (200, ["empresa"]))
        status, r = self.pedir("GET", "/api/correcoes")
        self.assertEqual((status, r["correcoes"][0]["quem"]), (200, "Hebert"))
        self.assertEqual(self.pedir("GET", "/api/correcoes", email=HEBERT)[0], 422)


class PedidoMalFeito(Api):
    def test_campos_tipos_formato_tamanho_e_rota(self):
        self.assertEqual(self.pedir("POST", "/api/evento/arquivar", {"evento": self.expo, "mais": 1})[0], 400)
        self.assertEqual(self.pedir("POST", "/api/evento/arquivar", {"evento": "1"})[0], 400)
        self.assertEqual(self.pedir("POST", "/api/evento/arquivar", b"{nao e json")[0], 400)
        self.assertEqual(self.pedir("POST", "/api/evento/arquivar", {"evento": self.expo}, tipo="text/plain")[0], 415)
        self.assertEqual(self.pedir("POST", "/api/evento/arquivar", b"x" * (api.LIMITE_CORPO + 1))[0], 413)
        self.assertEqual(self.pedir("POST", "/api/nao/existe", {"a": 1})[0], 404)
        self.assertEqual(self.pedir("GET", "/api/evento/arquivar")[0], 404)
        self.assertEqual(self.pedir("DELETE", "/api/dados")[0], 405)


class RotaEscondidaDoLote(Api):
    """E4 (Ricardo, 30/11/2026, read 19:23): o lote entra só pela conta configurada; para qualquer outra, a rota não existe."""

    def lote(self, email):
        return self.pedir("POST", "/api/lote", {"lote": {}, "simular": True}, email=email)

    def test_so_a_conta_configurada_ve_a_rota(self):
        self.assertEqual(self.lote(HEBERT)[0], 404)
        self.assertEqual(self.lote(RICARDO)[0], 404)  # sem a configuração "lote", ninguém
        with b.escrita(self.con, "teste"):
            self.con.execute("INSERT INTO config (chave, valor) VALUES ('lote', ?)", (json.dumps({"quem": self.ricardo}),))
        self.assertEqual(self.lote(HEBERT)[0], 404)
        self.assertIn(self.lote(RICARDO)[0], (200, 422))  # passou da porta: o lote vazio é do lote recusar


# Controles negativos: cada trava ou conferência é tirada e os testes dela TÊM de falhar
CONTROLES = {
    "a primeira trava, o convite do site": (api, "_convidado", lambda p: True, {"test_sem_o_convite_do_site_e_sem_acesso"}),
    "a segunda trava, o e-mail na Equipe": (b, "membro_pelo_email", lambda con, email: 1, {
        "test_fora_da_equipe_e_sem_acesso_com_o_email", "test_quem_sai_da_equipe_perde_o_acesso_no_proximo_pedido"}),
    "os campos exatos de cada rota": (api, "_campos_ok", lambda tipos, dados: True, {"test_campos_tipos_formato_tamanho_e_rota"}),
    "a rota escondida do lote": (b, "pode_carregar_lote", lambda *a: None, {"test_so_a_conta_configurada_ve_a_rota"}),
}


def rodar_controles():
    tudo_certo = True
    for nome, (modulo, funcao, sem_regra, esperados) in CONTROLES.items():
        original = getattr(modulo, funcao)
        setattr(modulo, funcao, sem_regra)
        try:
            testes = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
            todos = set(tb._nomes(testes))
            res = unittest.TextTestRunner(stream=io.StringIO()).run(testes)
        finally:
            setattr(modulo, funcao, original)
        falharam = {getattr(t, "test_case", t)._testMethodName for t, _ in res.failures + res.errors}
        nao, quebrou = esperados - falharam, bool(todos) and falharam >= todos
        print(f"Sem {nome}: {len(falharam)} teste(s) falham" + (f". NÃO falharam, e deviam: {', '.join(sorted(nao))}" if nao
              else ". TODOS falham: o ensaio quebrou" if quebrou else ", todos os dela."))
        tudo_certo &= not nao and not quebrou
    print("Controles negativos: OK" if tudo_certo else "Controles negativos: FALHOU")
    return tudo_certo


if __name__ == "__main__":
    for fluxo in (sys.stdout, sys.stderr):
        fluxo.reconfigure(encoding="utf-8", errors="replace")
    args = [a for a in sys.argv[1:] if a != "--pg"]

    def rodar():
        if args == ["--controles"]:
            return 0 if rodar_controles() else 1
        return 0 if unittest.main(argv=[sys.argv[0]] + args, exit=False).result.wasSuccessful() else 1

    if tb.PG:
        import pg_ensaio
        with pg_ensaio.servidor() as uri:
            tb._pg["uri"] = uri
            codigo = rodar()
    else:
        codigo = rodar()
    sys.exit(codigo)
