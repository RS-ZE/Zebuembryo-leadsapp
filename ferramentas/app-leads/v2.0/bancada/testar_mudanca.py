"""Bancada da mudança para o PostgreSQL (Release 2.1, fatia 11.4; 30/11/2026).

A costura aprovada (Ricardo, 30/11/2026, read 23:23: "Yes, OK"): a mudança (um backup da V2.0 para o PostgreSQL) e o
seu conferidor, linha a linha, em bases inventadas, com um controle negativo (uma linha mudada de propósito tem de
aparecer); os números novos não colidem com os antigos; a entrada escondida do lote fica com a conta de Ricardo; e a
cópia de todo dia, lida do PostgreSQL no formato dos backups da V2.0. Sempre no PostgreSQL de ensaio (pg_ensaio).

Uso:  python -I -B testar_mudanca.py
"""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

AQUI = Path(__file__).resolve().parent
for pasta in (AQUI, AQUI.parent / "base", AQUI.parent / "troca"):
    sys.path.insert(0, str(pasta))
import testar_base as tb  # noqa: E402  o esquema novo de cada teste no PostgreSQL de ensaio
import base_v2 as b  # noqa: E402
import backup_v2  # noqa: E402
import mudanca_pg as mp  # noqa: E402
import base_de_teste_azure as az  # noqa: E402

EMAIL = "ricardo@zebuembryo.com"


def base_inventada(caminho):
    """Uma base da 2.1 em SQLite com um pouco de tudo: equipe, evento, leads (um pessoal), contatos (um anulado), dados
    corrigidos, uma lista desfeita e outra que ficou."""
    con, ricardo = b.criar(caminho, "Ricardo Suarez")
    hebert = b.adicionar_membro(con, ricardo, "Hebert", "vendedor")
    expo = b.criar_evento(con, ricardo, "ExpoZebu 2026", "Feira", 2026, [ricardo, hebert])
    ana = b.novo_lead(con, hebert, expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, hebert)
    for i in (1, 2):
        b.registrar_contato(con, hebert, ana, {"id": f"man-{i}", "data": f"2026-11-2{i}T10:00", "canal": "WhatsApp",
                                               "direcao": "enviada", "resumo": f"Mensagem {i}"})
    b.editar_lead(con, hebert, ana, {"empresa": "Fazenda Boa"})
    b.anular_registro(con, hebert, "man-2", "registrado no lead errado")
    b.importar(con, ricardo, expo, [{"nome": f"Lista {i}", "telefone": f"+55 34 99000-{i:04d}"} for i in range(1, 4)],
               vendedores={"modo": "um", "vendedor": hebert})
    b.desfazer_importacao(con, ricardo, b.importacoes_do_evento(con, ricardo, expo)[0]["id"])
    b.importar(con, ricardo, expo, [{"nome": f"Outra {i}", "telefone": f"+55 34 99777-{i:04d}"} for i in range(1, 3)],
               vendedores={"modo": "um", "vendedor": hebert})
    b.novo_lead(con, ricardo, None, {"nome": "Pessoal", "telefone": "+55 34 98888-0000"})
    con.close()
    return ricardo, hebert, expo


class Mudanca(unittest.TestCase):
    def setUp(self):
        pasta = Path(tempfile.mkdtemp(prefix="mudanca-"))
        self.origem = pasta / "backup-v2.sqlite"
        self.ricardo, self.hebert, self.expo = base_inventada(self.origem)
        self.destino = tb.destino(self)

    def mover(self):
        mp.mover(self.origem, self.destino, email_ricardo=EMAIL)
        con = b.conectar(self.destino)
        self.addCleanup(con.close)
        return con

    def test_a_mudanca_copia_tudo_e_o_conferidor_nao_acha_diferenca(self):
        self.mover()
        self.assertEqual(mp.conferir(self.origem, self.destino), [])

    def test_o_conferidor_acha_uma_linha_mudada_de_proposito(self):
        con = self.mover()
        with b.escrita(con, "teste"):
            con.execute("UPDATE leads SET nome = 'Outra pessoa' WHERE nome = 'Ana'")
        diferencas = mp.conferir(self.origem, self.destino)
        self.assertTrue(any(d.startswith("leads:") for d in diferencas), diferencas)

    def test_os_numeros_novos_nao_colidem_e_o_registro_continua(self):
        con = self.mover()
        n_antes = con.execute("SELECT max(n) FROM alteracoes").fetchone()[0]
        iza = b.adicionar_membro(con, self.ricardo, "Iza", "vendedor")
        ev = b.criar_evento(con, self.ricardo, "Megaleite 2027", "Feira", 2027, [self.ricardo, iza])
        lead = b.novo_lead(con, iza, ev, {"nome": "Nova", "telefone": "+55 34 97777-1111"}, iza)
        self.assertGreater(iza, self.hebert)
        self.assertGreater(ev, self.expo)
        self.assertGreater(con.execute("SELECT min(n) FROM alteracoes WHERE registro = ?", (lead,)).fetchone()[0], n_antes)
        self.assertEqual(b.historico_do_lead(con, lead)[0]["texto"], "Cadastrado à mão por Iza")

    def test_o_lote_e_o_email_ficam_com_a_conta_de_ricardo(self):
        con = self.mover()
        self.assertEqual(b.membro_pelo_email(con, EMAIL), self.ricardo)
        b.pode_carregar_lote(con, self.ricardo)
        with self.assertRaises(b.Recusado):
            b.pode_carregar_lote(con, self.hebert)

    def test_a_mudanca_nunca_escreve_por_cima_de_uma_base(self):
        self.mover()
        with self.assertRaisesRegex(mp.MudancaRecusada, "já"):
            mp.mover(self.origem, self.destino, email_ricardo=EMAIL)

    def test_a_copia_de_todo_dia_volta_do_postgresql_no_formato_da_v2(self):
        self.mover()
        pasta = Path(tempfile.mkdtemp(prefix="copia-diaria-"))
        copia = mp.copiar_de_pg(self.destino, pasta / "copia.sqlite")
        self.assertEqual(mp.conferir(copia, self.destino), [])
        feito = backup_v2.fazer_backup(copia, pasta)
        self.assertTrue(feito.is_file())
        self.assertIn(feito.name, (pasta / "manifesto.csv").read_text(encoding="utf-8"))


class BaseDeTesteAzure(unittest.TestCase):
    """O passo 4 do site de teste (fatia 11.5, 01/12/2026): o banco criado com a ordem 'C', a base inventada carregada e
    conferida, uma senha com @ : / no endereço, e nunca por cima de uma base."""

    def test_cria_o_banco_em_C_carrega_confere_e_nao_escreve_por_cima(self):
        import psycopg
        from urllib.parse import urlsplit
        servidor = {"host": "127.0.0.1", "porta": urlsplit(tb._pg["uri"]).port, "usuario": "ensaio", "ssl": "disable"}

        def apagar():
            with psycopg.connect(az.endereco("x", "postgres", **servidor), autocommit=True) as c:
                c.execute(f"DROP DATABASE IF EXISTS {az.BANCO} WITH (FORCE)")
        self.addCleanup(apagar)
        self.assertEqual(az.preparar("s@:/nha%", EMAIL, **servidor), ("criado", []))
        con = b.conectar(az.endereco("x", az.BANCO, **servidor))
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT datcollate FROM pg_database WHERE datname = current_database()").fetchone()[0], "C")
        self.assertEqual(con.execute("SELECT email FROM equipe WHERE nome = 'Ricardo Suarez'").fetchone()[0], EMAIL)
        with self.assertRaisesRegex(mp.MudancaRecusada, "já"):
            az.preparar("x", EMAIL, **servidor)


# Controles negativos: cada cuidado da mudança é tirado e os testes dele TÊM de falhar
CONTROLES = {
    "os números seguintes depois do maior copiado": (mp, "IDENTIDADES", {}, {"test_os_numeros_novos_nao_colidem_e_o_registro_continua"}),
    "a senha codificada no endereço": (az, "quote", lambda s, safe="": s, {"test_cria_o_banco_em_C_carrega_confere_e_nao_escreve_por_cima"}),
    "o conferidor olha as linhas": (mp, "_linhas_de", lambda con, t, cols: [], {"test_o_conferidor_acha_uma_linha_mudada_de_proposito"}),
}


def rodar_controles():
    import io
    tudo_certo = True
    for nome, (modulo, nome_attr, sem, esperados) in CONTROLES.items():
        original = getattr(modulo, nome_attr)
        setattr(modulo, nome_attr, sem)
        try:
            testes = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
            todos = set(tb._nomes(testes))
            res = unittest.TextTestRunner(stream=io.StringIO()).run(testes)
        finally:
            setattr(modulo, nome_attr, original)
        falharam = {getattr(x, "test_case", x)._testMethodName for x, _ in res.failures + res.errors}
        nao, quebrou = esperados - falharam, bool(todos) and falharam >= todos
        print(f"Sem {nome}: {len(falharam)} teste(s) falham" + (f". NÃO falharam, e deviam: {', '.join(sorted(nao))}" if nao
              else ". TODOS falham: o ensaio quebrou" if quebrou else ", todos os dele."))
        tudo_certo &= not nao and not quebrou
    print("Controles negativos: OK" if tudo_certo else "Controles negativos: FALHOU")
    return tudo_certo


if __name__ == "__main__":
    for fluxo in (sys.stdout, sys.stderr):
        fluxo.reconfigure(encoding="utf-8", errors="replace")
    import pg_ensaio
    tb.PG = True
    args = sys.argv[1:]
    with pg_ensaio.servidor() as uri:
        tb._pg["uri"] = uri
        if args == ["--controles"]:
            ok = rodar_controles()
        else:
            ok = unittest.main(argv=sys.argv[:1] + args, exit=False).result.wasSuccessful()
    sys.exit(0 if ok else 1)
