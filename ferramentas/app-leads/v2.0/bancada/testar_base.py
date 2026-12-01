"""Bancada da base V2.0, costura 1: as funções de gravação (25/11/2026).

Cada teste cria uma base nova na memória, com dados inventados. Nunca a base viva.
Uso:  python -I -B testar_base.py
Controles negativos:  python -I -B testar_base.py --controles  (tira cada regra; os testes dela têm de falhar)
No PostgreSQL (Release 2.1, fatia 11.1, 30/11/2026): acrescente --pg. Os mesmos testes, num servidor de ensaio
(bancada/pg_ensaio.py), cada teste num esquema novo, apagado no fim. Os dois motores têm de dar o mesmo resultado.
"""
import io
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "base"))
import base_v2 as b  # noqa: E402

PG = "--pg" in sys.argv
_pg = {"uri": None, "n": 0}


def destino(caso):
    """":memory:" no SQLite. No PostgreSQL, um esquema novo só deste teste, apagado depois de a conexão fechar."""
    if not PG:
        return ":memory:"
    import psycopg
    _pg["n"] += 1
    esquema = f"t{_pg['n']}"
    with psycopg.connect(_pg["uri"], autocommit=True) as adm:
        adm.execute(f"CREATE SCHEMA {esquema}")

    def apagar():
        with psycopg.connect(_pg["uri"], autocommit=True) as adm:
            adm.execute(f"DROP SCHEMA {esquema} CASCADE")
    caso.addCleanup(apagar)
    return f"{_pg['uri']}?options=-csearch_path%3D{esquema}"


class Base(unittest.TestCase):
    """Uma base com Ricardo (Administrador), Hebert (Vendedor) e o evento ExpoZebu 2026 com os dois."""

    def setUp(self):
        # Na memória: cada teste tem a sua base, sem arquivo (os controles rodam a bancada inteira 12 vezes).
        # A troca e o servidor, que precisam de arquivo, têm as próprias bancadas.
        self.con, self.ricardo = b.criar(destino(self), "Ricardo Suarez")
        self.addCleanup(self.con.close)
        self.hebert = b.adicionar_membro(self.con, self.ricardo, "Hebert", "vendedor")
        self.expo = b.criar_evento(self.con, self.ricardo, "ExpoZebu 2026", "Feira", 2026, [self.ricardo, self.hebert])


class UmVendedorPorPessoa(Base):
    """D8: o vendedor pertence à pessoa."""

    def test_lead_a_mao_de_pessoa_conhecida_fica_com_o_vendedor_dela(self):
        b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, self.hebert)
        outro = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo, self.hebert])
        lead = b.novo_lead(self.con, self.ricardo, outro, {"nome": "Ana Paula", "telefone": "5534991112222", "pais": "Brasil"})
        self.assertEqual(b.vendedor_do_lead(self.con, lead), self.hebert)

    def test_pessoa_conhecida_nao_ganha_outro_vendedor_a_mao(self):
        b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, self.hebert)
        outro = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo, self.hebert])
        with self.assertRaisesRegex(b.Recusado, "Hebert"):
            b.novo_lead(self.con, self.ricardo, outro, {"nome": "Ana", "telefone": "5534991112222", "pais": "Brasil"}, self.ricardo)
        self.assertEqual(b.leads_do_evento(self.con, outro), [])

    def test_pessoa_conhecida_pelo_email_tambem(self):
        b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "email": "ana@fazenda.com"}, self.hebert)
        outro = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo, self.hebert])
        lead = b.novo_lead(self.con, self.ricardo, outro, {"nome": "Ana", "email": " Ana@Fazenda.com "})
        self.assertEqual(b.vendedor_do_lead(self.con, lead), self.hebert)

    def test_contato_novo_entra_na_pessoa(self):
        b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, self.hebert)
        outro = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo, self.hebert])
        b.novo_lead(self.con, self.ricardo, outro, {"nome": "Ana", "telefone": "5534991112222", "pais": "Brasil", "email": "ana@fazenda.com"})
        terceiro = b.criar_evento(self.con, self.ricardo, "Dia de campo", "Outro", 2026, [self.ricardo, self.hebert])
        lead = b.novo_lead(self.con, self.ricardo, terceiro, {"nome": "Ana", "email": "ana@fazenda.com"})
        self.assertEqual(b.vendedor_do_lead(self.con, lead), self.hebert)

    def test_telefone_de_uma_pessoa_e_email_de_outra_e_recusado(self):
        b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, self.hebert)
        b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Bruno", "email": "bruno@fazenda.com"}, self.ricardo)
        outro = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo, self.hebert])
        with self.assertRaisesRegex(b.Recusado, "duas pessoas"):
            b.novo_lead(self.con, self.ricardo, outro, {"nome": "?", "telefone": "5534991112222", "pais": "Brasil", "email": "bruno@fazenda.com"})
        self.assertEqual(b.leads_do_evento(self.con, outro), [])

    def test_vendedor_nao_grava_lead_da_pessoa_de_outro(self):
        b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Bruno", "telefone": "+57 300 111 2233"}, self.ricardo)
        outro = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo, self.hebert])
        with self.assertRaisesRegex(b.Recusado, "Ricardo Suarez"):
            b.novo_lead(self.con, self.hebert, outro, {"nome": "Bruno", "telefone": "573001112233", "ddi": "+57"})
        self.assertEqual(b.leads_do_evento(self.con, outro), [])


class ComAna(Base):
    """A base, mais Ana (de Hebert) no ExpoZebu 2026."""

    def setUp(self):
        super().setUp()
        self.ana = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, self.hebert)

    def contato(self, **mais):
        return {"id": "man-1", "data": "2026-11-25T10:00", "canal": "WhatsApp", "direcao": "enviada",
                "resumo": "Primeira mensagem", **mais}


class SoOVendedorRegistra(ComAna):
    """D8, D11: só o vendedor da pessoa registra contato e muda a etapa; os outros, o Administrador incluído, veem
    um cadeado."""

    def test_o_vendedor_registra(self):
        b.registrar_contato(self.con, self.hebert, self.ana, self.contato(), etapa="contatado", etapa_vista="nao_contatado")
        self.assertEqual(b.etapa_do_lead(self.con, self.ana), "contatado")
        self.assertEqual(len(b.contatos_do_lead(self.con, self.ana)), 1)

    def test_o_administrador_nao_registra_na_pessoa_de_outro(self):
        with self.assertRaisesRegex(b.Recusado, "Hebert"):
            b.registrar_contato(self.con, self.ricardo, self.ana, self.contato(), etapa="contatado", etapa_vista="nao_contatado")
        self.assertEqual(b.etapa_do_lead(self.con, self.ana), "nao_contatado")
        self.assertEqual(b.contatos_do_lead(self.con, self.ana), [])


class RegistroSeguro(ComAna):
    """Como hoje (Auditoria 02): repetir um registro não duplica; a etapa que a página mostrava precisa ser a atual;
    o que vem da página é conferido antes de gravar."""

    def test_repetir_o_mesmo_registro_nao_duplica(self):
        for _ in range(2):
            b.registrar_contato(self.con, self.hebert, self.ana, self.contato(), etapa="contatado", etapa_vista="nao_contatado")
        self.assertEqual(len(b.contatos_do_lead(self.con, self.ana)), 1)

    def test_o_mesmo_id_em_outro_lead_e_recusado(self):
        bia = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Bia", "telefone": "+55 34 99333-4444"})
        b.registrar_contato(self.con, self.hebert, self.ana, self.contato())
        with self.assertRaisesRegex(b.Recusado, "outro lead"):
            b.registrar_contato(self.con, self.hebert, bia, self.contato())
        self.assertEqual(b.contatos_do_lead(self.con, bia), [])

    def test_etapa_mudada_enquanto_a_ficha_estava_aberta(self):
        b.registrar_contato(self.con, self.hebert, self.ana, self.contato(), etapa="contatado", etapa_vista="nao_contatado")
        with self.assertRaisesRegex(b.Recusado, "mudou"):
            b.registrar_contato(self.con, self.hebert, self.ana, self.contato(id="man-2", direcao="recebida"),
                                etapa="interessado", etapa_vista="nao_contatado")
        self.assertEqual(b.etapa_do_lead(self.con, self.ana), "contatado")
        self.assertEqual(len(b.contatos_do_lead(self.con, self.ana)), 1)

    def test_o_que_vem_da_pagina_e_conferido(self):
        ruins = [{"data": "2026-13-40T10:00"}, {"data": "2099-01-01T10:00"}, {"resumo": "  "}, {"direcao": "talvez"},
                 {"canal": "Pombo-correio"}, {"id": "wa-123"}, {"extra": "x"}]
        for ruim in ruins:
            with self.subTest(ruim=ruim), self.assertRaises(b.Recusado):
                b.registrar_contato(self.con, self.hebert, self.ana, self.contato(**ruim))
        self.assertEqual(b.contatos_do_lead(self.con, self.ana), [])


class PassarAPessoa(Base):
    """D8: passar um lead passa a pessoa inteira, todos os leads dela; só um Administrador passa."""

    def setUp(self):
        super().setUp()
        self.ana = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, self.hebert)
        self.leilao = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo, self.hebert])
        self.ana2 = b.novo_lead(self.con, self.ricardo, self.leilao, {"nome": "Ana", "telefone": "5534991112222", "pais": "Brasil"})

    def test_passar_um_lead_passa_todos_os_da_pessoa(self):
        b.passar_pessoa(self.con, self.ricardo, self.ana, self.ricardo)
        self.assertEqual(b.vendedor_do_lead(self.con, self.ana), self.ricardo)
        self.assertEqual(b.vendedor_do_lead(self.con, self.ana2), self.ricardo)

    def test_o_historico_de_cada_lead_guarda_a_passagem(self):
        b.passar_pessoa(self.con, self.ricardo, self.ana2, self.ricardo)
        for lead in (self.ana, self.ana2):
            self.assertIn("Vendedor responsável: Hebert → Ricardo Suarez, por Ricardo Suarez",
                          [h["texto"] for h in b.historico_do_lead(self.con, lead)])

    def test_vendedor_nao_passa(self):
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.passar_pessoa(self.con, self.hebert, self.ana, self.ricardo)
        self.assertEqual(b.vendedor_do_lead(self.con, self.ana), self.hebert)


class ParaConferir(Base):
    """D9: um provável igual fica "Para conferir", sem vendedor, e nada se registra até um Administrador decidir."""

    def setUp(self):
        super().setUp()
        self.ana = b.novo_lead(self.con, self.hebert, self.expo,
                               {"nome": "Ana Souza", "telefone": "+55 34 99111-2222"}, self.hebert)
        self.leilao = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo, self.hebert])
        self.retido = b.lead_para_conferir(self.con, self.ricardo, self.leilao,
                                           {"nome": "Ana Souza", "telefone": "+55 34 98888-7777"}, self.ana)

    def test_fica_sem_vendedor_e_nada_se_registra(self):
        self.assertIsNone(b.vendedor_do_lead(self.con, self.retido))
        for quem in (self.ricardo, self.hebert):
            with self.assertRaisesRegex(b.Recusado, "Para conferir"):
                b.registrar_contato(self.con, quem, self.retido, {"id": "man-1", "data": "2026-11-25T10:00",
                                                                  "canal": "WhatsApp", "direcao": "enviada", "resumo": "Oi"})
        self.assertEqual(b.contatos_do_lead(self.con, self.retido), [])

    def test_mesma_pessoa_em_outro_evento_fica_com_o_vendedor_dela(self):
        b.decidir_conferir(self.con, self.ricardo, self.retido, "mesma")
        self.assertEqual(b.vendedor_do_lead(self.con, self.retido), self.hebert)
        novo = b.criar_evento(self.con, self.ricardo, "Dia de campo", "Outro", 2026, [self.ricardo, self.hebert])
        lead = b.novo_lead(self.con, self.ricardo, novo, {"nome": "Ana", "telefone": "5534988887777", "pais": "Brasil"})
        self.assertEqual(b.vendedor_do_lead(self.con, lead), self.hebert)  # o telefone novo entrou na pessoa

    def test_mesma_pessoa_no_mesmo_evento_junta_ao_lead_que_ja_existe(self):
        retido = b.lead_para_conferir(self.con, self.ricardo, self.expo,
                                      {"nome": "Ana Souza", "email": "ana@fazenda.com"}, self.ana)
        b.decidir_conferir(self.con, self.ricardo, retido, "mesma")
        self.assertEqual(b.leads_do_evento(self.con, self.expo), [self.ana])
        outro = b.criar_evento(self.con, self.ricardo, "Dia de campo", "Outro", 2026, [self.ricardo, self.hebert])
        lead = b.novo_lead(self.con, self.ricardo, outro, {"nome": "Ana", "email": "ana@fazenda.com"})
        self.assertEqual(b.vendedor_do_lead(self.con, lead), self.hebert)

    def test_pessoa_diferente_vira_lead_novo_com_o_vendedor_escolhido(self):
        b.decidir_conferir(self.con, self.ricardo, self.retido, "diferente", self.ricardo)
        self.assertEqual(b.vendedor_do_lead(self.con, self.retido), self.ricardo)
        self.assertEqual(b.vendedor_do_lead(self.con, self.ana), self.hebert)

    def test_so_o_administrador_decide(self):
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.decidir_conferir(self.con, self.hebert, self.retido, "mesma")
        self.assertIsNone(b.vendedor_do_lead(self.con, self.retido))


class QuemPodeOQue(Base):
    """D11: a tabela de quem pode o quê (seção 5 do desenho)."""

    def setUp(self):
        super().setUp()
        self.celia = b.adicionar_membro(self.con, self.ricardo, "Célia", "leitura")

    def test_somente_leitura_nao_grava_lead(self):
        with self.assertRaisesRegex(b.Recusado, "Somente leitura"):
            b.novo_lead(self.con, self.celia, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, self.ricardo)
        self.assertEqual(b.leads_do_evento(self.con, self.expo), [])

    def test_vendedor_nao_cria_evento_nem_mexe_na_equipe(self):
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.criar_evento(self.con, self.hebert, "Feira X", "Feira", 2026, [self.hebert])
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.adicionar_membro(self.con, self.hebert, "Fulano", "administrador")

    def test_lead_novo_do_vendedor_fica_com_ele(self):
        lead = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"})
        self.assertEqual(b.vendedor_do_lead(self.con, lead), self.hebert)

    def test_vendedor_nao_cria_pessoa_nova_para_outro(self):
        with self.assertRaisesRegex(b.Recusado, "para si"):
            b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, self.ricardo)

    def test_o_vendedor_de_pessoa_nova_e_do_evento(self):
        leilao = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo])
        with self.assertRaisesRegex(b.Recusado, "vendedores deste evento"):
            b.novo_lead(self.con, self.ricardo, leilao, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, self.hebert)
        with self.assertRaisesRegex(b.Recusado, "vendedor responsável"):
            b.novo_lead(self.con, self.ricardo, leilao, {"nome": "Ana", "telefone": "+55 34 99111-2222"})
        self.assertEqual(b.leads_do_evento(self.con, leilao), [])


class EtapasPorEvento(Base):
    """D14: cada evento começa das "Etapas padrão" e ajusta as suas; quatro ficam fixas; tirar uma etapa com leads
    pergunta para onde eles vão; só um Administrador muda etapas."""

    def etapas(self, evento):
        return [e["id"] for e in b.etapas_do_evento(self.con, evento)]

    def test_evento_novo_comeca_das_etapas_padrao(self):
        self.assertEqual(self.etapas(self.expo), ["nao_contatado", "contatado", "curioso", "interessado", "oportunidade",
                                                  "proposta", "fechado", "perdido"])
        self.assertEqual(b.etapas_do_evento(self.con, self.expo)[2]["nome"], "RUIM")

    def test_contato_com_etapa_que_o_evento_nao_tem_e_recusado(self):
        ana = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"})
        with self.assertRaisesRegex(b.Recusado, "etapa"):
            b.registrar_contato(self.con, self.hebert, ana, {"id": "man-1", "data": "2026-11-25T10:00", "canal": "WhatsApp",
                                                             "direcao": "enviada", "resumo": "Oi"}, etapa="visita",
                                etapa_vista="nao_contatado")
        self.assertEqual(b.contatos_do_lead(self.con, ana), [])

    def test_etapa_nova_num_evento_nao_muda_os_outros(self):
        leilao = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo])
        novas = b.etapas_do_evento(self.con, self.expo) + [
            {"id": "visita", "nome": "Visita marcada", "cor": "#123456", "grupo": "oportunidade", "descricao": ""}]
        b.salvar_etapas(self.con, self.ricardo, self.expo, novas)
        self.assertIn("visita", self.etapas(self.expo))
        self.assertNotIn("visita", self.etapas(leilao))
        self.assertNotIn("visita", self.etapas(None))  # as Etapas padrão

    def test_as_quatro_fixas_nao_saem(self):
        for fixa in ("nao_contatado", "contatado", "interessado", "fechado"):
            sem = [e for e in b.etapas_do_evento(self.con, self.expo) if e["id"] != fixa]
            with self.assertRaisesRegex(b.Recusado, "fixa"):
                b.salvar_etapas(self.con, self.ricardo, self.expo, sem)
        self.assertEqual(len(self.etapas(self.expo)), 8)

    def test_tirar_etapa_com_leads_pede_para_onde_vao(self):
        ana = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"})
        b.registrar_contato(self.con, self.hebert, ana, {"id": "man-1", "data": "2026-11-25T10:00", "canal": "WhatsApp",
                                                         "direcao": "recebida", "resumo": "Quero saber"}, etapa="curioso",
                            etapa_vista="nao_contatado")
        sem_ruim = [e for e in b.etapas_do_evento(self.con, self.expo) if e["id"] != "curioso"]
        with self.assertRaisesRegex(b.Recusado, "1 lead"):
            b.salvar_etapas(self.con, self.ricardo, self.expo, sem_ruim)
        self.assertEqual(b.etapa_do_lead(self.con, ana), "curioso")
        b.salvar_etapas(self.con, self.ricardo, self.expo, sem_ruim, destino={"curioso": "contatado"})
        self.assertEqual(b.etapa_do_lead(self.con, ana), "contatado")

    def test_vendedor_nao_muda_etapas(self):
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.salvar_etapas(self.con, self.hebert, self.expo, b.etapas_do_evento(self.con, self.expo)[:-1])
        self.assertEqual(len(self.etapas(self.expo)), 8)


class LeadsPessoais(Base):
    """D5, D7: os leads pessoais de cada vendedor; "Levar para um evento" (desenho, seção 5)."""

    def setUp(self):
        super().setUp()
        self.celia = b.adicionar_membro(self.con, self.ricardo, "Célia", "leitura")
        self.dani = b.novo_lead(self.con, self.hebert, None, {"nome": "Dani", "telefone": "+55 34 99555-6666",
                                                              "como_chegou": "Indicação do Bruno"})
        self.rui = b.novo_lead(self.con, self.ricardo, None, {"nome": "Rui", "telefone": "+55 34 99777-8888"})

    def test_lead_pessoal_e_de_quem_cadastra(self):
        self.assertEqual(b.vendedor_do_lead(self.con, self.dani), self.hebert)
        self.assertEqual(b.vendedor_do_lead(self.con, self.rui), self.ricardo)
        with self.assertRaisesRegex(b.Recusado, "quem o cadastra"):
            b.novo_lead(self.con, self.ricardo, None, {"nome": "Eva", "telefone": "+55 34 91234-5678"}, self.hebert)

    def test_pessoa_de_outro_nao_vira_lead_pessoal_nem_do_administrador(self):
        with self.assertRaisesRegex(b.Recusado, "Hebert"):
            b.novo_lead(self.con, self.ricardo, None, {"nome": "Dani", "telefone": "5534995556666", "pais": "Brasil"})
        self.assertEqual(b.leads_pessoais(self.con, self.ricardo), [self.dani, self.rui])

    def test_cada_um_ve_os_seus_o_administrador_todos_e_somente_leitura_nenhum(self):
        self.assertEqual(b.leads_pessoais(self.con, self.hebert), [self.dani])
        self.assertEqual(b.leads_pessoais(self.con, self.ricardo), [self.dani, self.rui])
        self.assertEqual(b.leads_pessoais(self.con, self.celia), [])

    def test_levar_para_um_evento_leva_o_historico(self):
        b.registrar_contato(self.con, self.hebert, self.dani, {"id": "man-1", "data": "2026-11-20T09:00",
                                                               "canal": "WhatsApp", "direcao": "enviada", "resumo": "Oi"})
        b.levar_para_evento(self.con, self.hebert, self.dani, self.expo)
        self.assertEqual(b.leads_do_evento(self.con, self.expo), [self.dani])
        self.assertEqual(len(b.contatos_do_lead(self.con, self.dani)), 1)
        self.assertEqual(b.leads_pessoais(self.con, self.hebert), [])

    def test_levar_so_para_evento_organico_onde_o_vendedor_trabalha(self):
        pago = b.criar_evento(self.con, self.ricardo, "Tráfego pago 2026", "Tráfego pago", 2026, [self.ricardo, self.hebert])
        so_ricardo = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo])
        with self.assertRaisesRegex(b.Recusado, "tráfego pago"):
            b.levar_para_evento(self.con, self.hebert, self.dani, pago)
        with self.assertRaisesRegex(b.Recusado, "vendedores deste evento"):
            b.levar_para_evento(self.con, self.hebert, self.dani, so_ricardo)
        with self.assertRaisesRegex(b.Recusado, "vendedores deste evento"):  # o vendedor DO LEAD, não quem leva
            b.levar_para_evento(self.con, self.ricardo, self.dani, so_ricardo)
        self.assertEqual(b.leads_pessoais(self.con, self.hebert), [self.dani])

    def test_quem_leva_e_sem_volta(self):
        # o painel aprovado (textos das telas, "Levar para um evento") mostra o Administrador levando o lead de Hebert
        outro = b.adicionar_membro(self.con, self.ricardo, "Vendedor Exemplo", "vendedor")
        with self.assertRaisesRegex(b.Recusado, "Hebert"):
            b.levar_para_evento(self.con, outro, self.dani, self.expo)
        with self.assertRaisesRegex(b.Recusado, "Somente leitura|Hebert"):
            b.levar_para_evento(self.con, self.celia, self.dani, self.expo)
        b.levar_para_evento(self.con, self.ricardo, self.dani, self.expo)
        self.assertEqual(b.vendedor_do_lead(self.con, self.dani), self.hebert)
        leilao = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo, self.hebert])
        with self.assertRaisesRegex(b.Recusado, "pessoais"):
            b.levar_para_evento(self.con, self.hebert, self.dani, leilao)


class NovoLeadAMao(ComAna):
    """A tela "Novo lead" (textos aprovados): a etapa, a data do primeiro contato do lead, e as recusas com o motivo."""

    def test_etapa_e_data_do_primeiro_contato(self):
        bia = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Bia", "telefone": "+55 34 99333-4444"},
                          etapa="contatado", entrada="2026-11-20")
        self.assertEqual((b.etapa_do_lead(self.con, bia), b.lead(self.con, bia)["entrada"]), ("contatado", "2026-11-20"))
        for ruim in ({"etapa": "visita"}, {"entrada": "2099-01-01"}, {"entrada": "20/11/2026"}):
            with self.subTest(ruim=ruim), self.assertRaises(b.Recusado):
                b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Cid", "telefone": "+55 34 99444-5555"}, **ruim)
        with self.assertRaisesRegex(b.Recusado, "próxima ação"):
            b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Cid", "telefone": "+55 34 99444-5555",
                                                            "proxima_acao_data": "31/11"})
        self.assertEqual(len(b.leads_do_evento(self.con, self.expo)), 2)

    def test_a_mesma_pessoa_no_mesmo_evento_e_recusada_com_o_motivo(self):
        with self.assertRaisesRegex(b.Recusado, "já é um lead deste evento"):
            b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana Paula", "telefone": "5534991112222", "pais": "Brasil"})
        self.assertEqual(b.leads_do_evento(self.con, self.expo), [self.ana])

    def test_vendedor_que_saiu_da_equipe_a_pessoa_vai_para_o_escolhido(self):
        ex = b.adicionar_membro(self.con, self.ricardo, "Ex-vendedor Exemplo", "vendedor")
        leilao = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo, ex])
        b.novo_lead(self.con, ex, leilao, {"nome": "Edu", "telefone": "+55 34 99888-1111"})
        with b.escrita(self.con, "teste"):  # saiu sem a divisão (uma base antiga): a pessoa ficou com ele
            self.con.execute("UPDATE equipe SET ativo = 0 WHERE id = ?", (ex,))
        edu = b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Edu", "telefone": "5534998881111", "pais": "Brasil"}, self.hebert)
        self.assertEqual(b.vendedor_do_lead(self.con, edu), self.hebert)

    def test_lead_pessoal_de_quem_esta_num_evento_aberto_e_recusado(self):
        with self.assertRaisesRegex(b.Recusado, "já está em ExpoZebu 2026"):
            b.novo_lead(self.con, self.hebert, None, {"nome": "Ana", "telefone": "5534991112222", "pais": "Brasil"})
        b.arquivar_evento(self.con, self.ricardo, self.expo)
        b.novo_lead(self.con, self.hebert, None, {"nome": "Ana", "telefone": "5534991112222", "pais": "Brasil"})
        self.assertEqual(len(b.leads_pessoais(self.con, self.hebert)), 1)


class QuemEAPessoa(ComAna):
    """A conferência ao vivo da tela "Novo lead": quem é a pessoa deste telefone ou e-mail, e com quem ela está."""

    def test_pela_telefone_ou_email(self):
        p = b.quem_e_a_pessoa(self.con, self.ricardo, {"telefone": "+55 (34) 99111-2222"})
        self.assertEqual((p["vendedor_id"], p["vendedor"], p["ativo"]), (self.hebert, "Hebert", True))
        self.assertEqual([(x["lead"], x["onde"], x["etapa"]) for x in p["leads"]], [(self.ana, "ExpoZebu 2026", "Não contatado")])
        self.assertIsNone(b.quem_e_a_pessoa(self.con, self.ricardo, {"telefone": "+57 300 000 0000"}))

    def test_telefone_de_uma_e_email_de_outra(self):
        b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Bia", "email": "bia@fazenda.com"}, self.ricardo)
        p = b.quem_e_a_pessoa(self.con, self.ricardo, {"telefone": "5534991112222", "pais": "Brasil", "email": "bia@fazenda.com"})
        self.assertEqual(p, {"conflito": True})

    def test_o_lead_pessoal_de_outro_vendedor_nao_mostra_qual(self):
        dani = b.novo_lead(self.con, self.hebert, None, {"nome": "Dani", "telefone": "+55 34 99555-6666"})
        outro = b.adicionar_membro(self.con, self.ricardo, "Vendedor Exemplo", "vendedor")
        visto = b.quem_e_a_pessoa(self.con, outro, {"telefone": "5534995556666", "pais": "Brasil"})
        self.assertEqual([(x["lead"], x["onde"]) for x in visto["leads"]], [(None, "Leads pessoais")])
        self.assertEqual(b.quem_e_a_pessoa(self.con, self.ricardo, {"telefone": "5534995556666", "pais": "Brasil"})["leads"][0]["lead"], dani)


class ConfiguracoesDoEvento(Base):
    """Q7 (os campos de cada evento), D6 (dinheiro só no tráfego pago), D2 (arquivar e restaurar)."""

    CAMPOS = [{"chave": "rebanho", "rotulo": "Rebanho (cabeças)", "tipo": "Número"},
              {"chave": "raca", "rotulo": "Raça de interesse", "tipo": "Lista", "opcoes": ["Nelore", "Brahman"]}]

    def test_campos_do_evento_guardam_os_valores_do_lead(self):
        b.salvar_campos_evento(self.con, self.ricardo, self.expo, self.CAMPOS)
        ana = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222",
                                                             "rebanho": "1200", "raca": "Brahman"})
        self.assertEqual(b.campos_do_lead(self.con, ana), {"rebanho": "1200", "raca": "Brahman"})

    def test_valor_que_o_campo_nao_aceita_e_recusado(self):
        b.salvar_campos_evento(self.con, self.ricardo, self.expo, self.CAMPOS)
        for ruim in ({"rebanho": "muitas"}, {"raca": "Angus"}, {"cor_do_trator": "azul"}):
            with self.subTest(ruim=ruim), self.assertRaises(b.Recusado):
                b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222", **ruim})
        self.assertEqual(b.leads_do_evento(self.con, self.expo), [])

    def test_vendedor_nao_muda_os_campos_nem_o_dinheiro(self):
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.salvar_campos_evento(self.con, self.hebert, self.expo, self.CAMPOS)
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.salvar_dinheiro(self.con, self.hebert, self.expo, {"receita": 1000})

    def test_dinheiro_de_anuncio_so_no_trafego_pago(self):
        pago = b.criar_evento(self.con, self.ricardo, "Tráfego pago 2026", "Tráfego pago", 2026, [self.ricardo])
        b.salvar_dinheiro(self.con, self.ricardo, pago, {"investimento": 5000, "impressoes": 80000, "cliques": 1200,
                                                         "receita": 30000})
        self.assertEqual(b.dinheiro_do_evento(self.con, pago)["investimento"], 5000)
        with self.assertRaisesRegex(b.Recusado, "orgânico"):
            b.salvar_dinheiro(self.con, self.ricardo, self.expo, {"investimento": 100})
        b.salvar_dinheiro(self.con, self.ricardo, self.expo, {"receita": 45000})
        self.assertEqual(b.dinheiro_do_evento(self.con, self.expo),
                         {"investimento": None, "impressoes": None, "cliques": None, "receita": 45000})
        with self.assertRaises(b.Recusado):
            b.salvar_dinheiro(self.con, self.ricardo, pago, {"investimento": -1})

    def test_evento_arquivado_e_somente_leitura_ate_restaurar(self):
        ana = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"})
        b.arquivar_evento(self.con, self.ricardo, self.expo)
        contato = {"id": "man-1", "data": "2026-11-25T10:00", "canal": "WhatsApp", "direcao": "enviada", "resumo": "Oi"}
        with self.assertRaisesRegex(b.Recusado, "arquivado"):
            b.registrar_contato(self.con, self.hebert, ana, contato)
        with self.assertRaisesRegex(b.Recusado, "arquivado"):
            b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Bia", "telefone": "+55 34 99333-4444"})
        b.restaurar_evento(self.con, self.ricardo, self.expo)
        b.registrar_contato(self.con, self.hebert, ana, contato)
        self.assertEqual(len(b.contatos_do_lead(self.con, ana)), 1)

    def test_os_dados_dizem_quando_o_evento_foi_arquivado(self):
        quando = lambda: next(e for e in b.dados(self.con, self.ricardo)["eventos"] if e["id"] == self.expo)["arquivado_em"]
        self.assertIsNone(quando())
        b.arquivar_evento(self.con, self.ricardo, self.expo)
        self.assertRegex(quando(), r"^20\d\d-\d\d-\d\dT\d\d:\d\d")
        b.restaurar_evento(self.con, self.ricardo, self.expo)
        self.assertIsNone(quando())

    def test_vendedor_nao_arquiva(self):
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.arquivar_evento(self.con, self.hebert, self.expo)

    def test_lead_pessoal_so_vai_para_evento_ativo(self):
        dani = b.novo_lead(self.con, self.hebert, None, {"nome": "Dani", "telefone": "+55 34 99555-6666"})
        b.mudar_situacao(self.con, self.ricardo, self.expo, "Encerrado")
        with self.assertRaisesRegex(b.Recusado, "Ativo"):
            b.levar_para_evento(self.con, self.hebert, dani, self.expo)


class SairDaEquipe(Base):
    """D3: as pessoas de quem sai vão para os outros vendedores de cada evento, divididas por igual, ou todas para
    um; o nome fica no histórico."""

    def setUp(self):
        super().setUp()
        self.iza = b.adicionar_membro(self.con, self.ricardo, "Iza", "vendedor")
        self.feira = b.criar_evento(self.con, self.ricardo, "Feira X", "Feira", 2026, [self.ricardo, self.hebert, self.iza])
        self.leads = [b.novo_lead(self.con, self.hebert, self.feira, {"nome": f"P{i}", "telefone": f"+55 34 9900{i}-0000"})
                      for i in range(4)]

    def test_todas_para_um(self):
        b.sair_da_equipe(self.con, self.ricardo, self.hebert, para=self.iza)
        self.assertEqual({b.vendedor_do_lead(self.con, lead) for lead in self.leads}, {self.iza})
        self.assertIn("Vendedor responsável: Hebert → Iza, por Ricardo Suarez",
                      [h["texto"] for h in b.historico_do_lead(self.con, self.leads[0])])

    def test_divididas_por_igual_entre_os_outros_do_evento(self):
        b.sair_da_equipe(self.con, self.ricardo, self.hebert)
        donos = [b.vendedor_do_lead(self.con, lead) for lead in self.leads]
        self.assertEqual(sorted(donos.count(v) for v in (self.ricardo, self.iza)), [2, 2])

    def test_os_dados_dizem_quando_a_pessoa_saiu(self):
        saiu = lambda: {m["id"]: m["saiu_em"] for m in b.dados(self.con, self.ricardo)["equipe"]}[self.hebert]
        self.assertIsNone(saiu())
        b.sair_da_equipe(self.con, self.ricardo, self.hebert, para=self.iza)
        self.assertRegex(saiu(), r"^20\d\d-\d\d-\d\dT\d\d:\d\d")

    def test_quem_saiu_nao_grava_mais(self):
        b.sair_da_equipe(self.con, self.ricardo, self.hebert, para=self.iza)
        with self.assertRaisesRegex(b.Recusado, "Equipe"):
            b.novo_lead(self.con, self.hebert, self.feira, {"nome": "Z", "telefone": "+55 34 91111-0000"})
        with self.assertRaisesRegex(b.Recusado, "Equipe"):
            b.novo_lead(self.con, self.ricardo, self.feira, {"nome": "Z", "telefone": "+55 34 91111-0000"}, self.hebert)

    def test_so_o_administrador_e_num_evento_sem_outro_vendedor_fica_com_o_administrador(self):
        # o texto aprovado (maquete 11): "Num evento sem outro vendedor, os leads ficam com o Administrador."
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.sair_da_equipe(self.con, self.hebert, self.iza)
        with self.assertRaisesRegex(b.Recusado, "Administrador"):  # maquete 11: o Administrador não sai por aqui
            b.sair_da_equipe(self.con, self.ricardo, self.ricardo)
        so_hebert =b.criar_evento(self.con, self.ricardo, "Lista Y", "Lista de prospects", 2026, [self.hebert])
        q = b.novo_lead(self.con, self.hebert, so_hebert, {"nome": "Q", "telefone": "+55 34 92222-0000"})
        celia = b.adicionar_membro(self.con, self.ricardo, "Célia", "leitura")
        b.sair_da_equipe(self.con, self.ricardo, self.iza, para=self.ricardo)
        b.sair_da_equipe(self.con, self.ricardo, self.hebert)
        self.assertEqual(b.vendedor_do_lead(self.con, q), self.ricardo)
        self.assertNotEqual(b.vendedor_do_lead(self.con, self.leads[0]), celia)


class ConfigurarEvento(Base):
    """As configurações do evento (a página 1 dele): tudo o que a tela salva vai numa gravação só (D6, D8, D14, Q7)."""

    def form(self, **mudar):
        f = {"nome": "ExpoZebu 2026", "tipo": "Feira", "situacao": "Ativo", "local": "", "inicio": "", "fim": "",
             "vendedores": [self.ricardo, self.hebert], "passar": {}, "etapas": b.etapas_do_evento(self.con, self.expo),
             "destino": {}, "campos": [], "dinheiro": {"receita": None}}
        f.update(mudar)
        return f

    def evento(self, eid=None):
        return next(e for e in b.dados(self.con, self.ricardo)["eventos"] if e["id"] == (eid or self.expo))

    def test_nome_tipo_situacao_local_e_datas_o_ano_segue_o_inicio(self):
        b.configurar_evento(self.con, self.ricardo, self.expo, **self.form(
            nome="ExpoZebu 2027", situacao="Encerrado", local="Uberaba, MG", inicio="2027-04-30", fim="2027-05-09"))
        e = self.evento()
        self.assertEqual([e["nome"], e["situacao"], e["local"], e["inicio"], e["fim"], e["ano"]],
                         ["ExpoZebu 2027", "Encerrado", "Uberaba, MG", "2027-04-30", "2027-05-09", 2027])

    def test_nome_repetido_e_datas_ruins_sao_recusados(self):
        b.criar_evento(self.con, self.ricardo, "Megaleite 2026", "Feira", 2026, [self.ricardo])
        for ruim in ({"nome": "Megaleite 2026"}, {"nome": " "}, {"inicio": "2026-05-10", "fim": "2026-05-02"},
                     {"inicio": "2026-02-30"}, {"tipo": "Leilão"}, {"situacao": "Pausado"}):
            with self.subTest(ruim=ruim), self.assertRaises(b.Recusado):
                b.configurar_evento(self.con, self.ricardo, self.expo, **self.form(**ruim))
        self.assertEqual(self.evento()["nome"], "ExpoZebu 2026")

    def test_tirar_um_vendedor_passa_as_pessoas_dele_neste_evento(self):
        leads = [b.novo_lead(self.con, self.hebert, self.expo, {"nome": f"P{i}", "telefone": f"+55 34 9800{i}-0000"})
                 for i in range(2)]
        with self.assertRaisesRegex(b.Recusado, "Hebert"):
            b.configurar_evento(self.con, self.ricardo, self.expo, **self.form(nome="Outro nome", vendedores=[self.ricardo]))
        self.assertEqual(self.evento()["nome"], "ExpoZebu 2026")  # tudo ou nada
        b.configurar_evento(self.con, self.ricardo, self.expo, **self.form(
            vendedores=[self.ricardo], passar={str(self.hebert): self.ricardo}))
        self.assertEqual({b.vendedor_do_lead(self.con, lead) for lead in leads}, {self.ricardo})
        self.assertEqual(self.evento()["vendedores"], [self.ricardo])
        self.assertIn("Vendedor responsável: Hebert → Ricardo Suarez, por Ricardo Suarez",
                      [h["texto"] for h in b.historico_do_lead(self.con, leads[0])])

    def test_vendedores_da_equipe_e_pelo_menos_um(self):
        celia = b.adicionar_membro(self.con, self.ricardo, "Célia", "leitura")
        for ruim in ([], [self.ricardo, celia], [self.ricardo, 99], [self.ricardo, self.ricardo]):
            with self.subTest(vendedores=ruim), self.assertRaises(b.Recusado):
                b.configurar_evento(self.con, self.ricardo, self.expo, **self.form(vendedores=ruim))
        b.novo_lead(self.con, self.hebert, self.expo, {"nome": "P", "telefone": "+55 34 98000-0000"})
        with self.assertRaisesRegex(b.Recusado, "Hebert"):  # passar para quem não fica no evento
            b.configurar_evento(self.con, self.ricardo, self.expo, **self.form(
                vendedores=[self.ricardo], passar={str(self.hebert): self.hebert}))

    def test_tipo_organico_nao_tem_dinheiro_de_anuncio(self):
        pago = b.criar_evento(self.con, self.ricardo, "Tráfego pago 2026", "Tráfego pago", 2026, [self.ricardo])
        b.salvar_dinheiro(self.con, self.ricardo, pago, {"investimento": 5000, "impressoes": 80000, "cliques": 1200})
        f = self.form(nome="Tráfego pago 2026", vendedores=[self.ricardo], etapas=b.etapas_do_evento(self.con, pago))
        with self.assertRaisesRegex(b.Recusado, "orgânico"):
            b.configurar_evento(self.con, self.ricardo, pago, **{**f, "dinheiro": {"investimento": 5000, "receita": 900}})
        b.configurar_evento(self.con, self.ricardo, pago, **{**f, "dinheiro": {"receita": 900}})
        self.assertEqual(b.dinheiro_do_evento(self.con, pago),
                         {"investimento": None, "impressoes": None, "cliques": None, "receita": 900})
        b.configurar_evento(self.con, self.ricardo, pago, **{**f, "tipo": "Tráfego pago",
                                                             "dinheiro": {"investimento": 100, "cliques": 3, "receita": 900}})
        self.assertEqual(b.dinheiro_do_evento(self.con, pago)["investimento"], 100)

    def test_etapas_e_campos_na_mesma_gravacao_e_tudo_ou_nada(self):
        etapas = b.etapas_do_evento(self.con, self.expo) + [
            {"id": "visita", "nome": "Visita", "cor": "#123456", "grupo": "oportunidade", "descricao": ""}]
        campos = [{"chave": "rebanho", "rotulo": "Rebanho", "tipo": "Número"}]
        with self.assertRaises(b.Recusado):
            b.configurar_evento(self.con, self.ricardo, self.expo, **self.form(
                etapas=etapas, campos=campos, dinheiro={"receita": -1}))
        self.assertEqual([len(b.etapas_do_evento(self.con, self.expo)), self.evento()["campos"]], [8, []])
        b.configurar_evento(self.con, self.ricardo, self.expo, **self.form(etapas=etapas, campos=campos))
        self.assertEqual([len(b.etapas_do_evento(self.con, self.expo)), [c["chave"] for c in self.evento()["campos"]]],
                         [9, ["rebanho"]])

    def test_so_o_administrador_e_nunca_num_arquivado(self):
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.configurar_evento(self.con, self.hebert, self.expo, **self.form())
        b.arquivar_evento(self.con, self.ricardo, self.expo)
        with self.assertRaisesRegex(b.Recusado, "arquivado"):
            b.configurar_evento(self.con, self.ricardo, self.expo, **self.form())


class Padroes(Base):
    """Etapas padrão, prazos e canais (as Configurações de hoje, D14): uma gravação só."""

    def form(self, **mudar):
        f = {"etapas": b.etapas_do_evento(self.con, None), "destino": {}, "prazos": {"atencaoDias": 7, "atrasoDias": 14},
             "canais": ["WhatsApp", "E-mail", "Ligação", "Presencial"]}
        f.update(mudar)
        return f

    def test_um_evento_novo_comeca_das_etapas_padrao(self):
        etapas = [e for e in b.etapas_do_evento(self.con, None) if e["id"] != "curioso"]
        b.salvar_padroes(self.con, self.ricardo, **self.form(etapas=etapas))
        novo = b.criar_evento(self.con, self.ricardo, "Megaleite 2026", "Feira", 2026, [self.ricardo])
        self.assertNotIn("curioso", [e["id"] for e in b.etapas_do_evento(self.con, novo)])
        self.assertIn("curioso", [e["id"] for e in b.etapas_do_evento(self.con, self.expo)])  # os eventos que existem ficam

    def test_uma_etapa_padrao_com_leads_pessoais_pede_destino(self):
        dani = b.novo_lead(self.con, self.hebert, None, {"nome": "Dani", "telefone": "+55 34 99555-6666"}, etapa="curioso")
        etapas = [e for e in b.etapas_do_evento(self.con, None) if e["id"] != "curioso"]
        with self.assertRaisesRegex(b.Recusado, "a etapa RUIM tem 1 lead: escolha para qual etapa ele vai"):
            b.salvar_padroes(self.con, self.ricardo, **self.form(etapas=etapas))
        b.salvar_padroes(self.con, self.ricardo, **self.form(etapas=etapas, destino={"curioso": "contatado"}))
        self.assertEqual(b.etapa_do_lead(self.con, dani), "contatado")

    def test_prazos(self):
        b.salvar_padroes(self.con, self.ricardo, **self.form(prazos={"atencaoDias": 4, "atrasoDias": 9}))
        self.assertEqual(b.dados(self.con, self.ricardo)["config"]["prazos"], {"atencaoDias": 4, "atrasoDias": 9})
        for ruim in ({"atencaoDias": 9, "atrasoDias": 9}, {"atencaoDias": 0, "atrasoDias": 9}, {"atencaoDias": "4", "atrasoDias": 9},
                     {"atencaoDias": 4}, {"atencaoDias": 4, "atrasoDias": 9, "outro": 1}, {"atencaoDias": 4, "atrasoDias": 400}):
            with self.subTest(prazos=ruim), self.assertRaises(b.Recusado):
                b.salvar_padroes(self.con, self.ricardo, **self.form(prazos=ruim))

    def test_canais_um_canal_com_contatos_fica(self):
        ana = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"})
        b.registrar_contato(self.con, self.hebert, ana, {"id": "man-1", "data": "2026-11-25T10:00", "canal": "Ligação",
                                                         "direcao": "enviada", "resumo": "Oi"})
        b.salvar_padroes(self.con, self.ricardo, **self.form(canais=["WhatsApp", "Ligação", "Visita"]))
        self.assertEqual(b.dados(self.con, self.ricardo)["canais"], ["WhatsApp", "Ligação", "Visita"])
        for ruim in (["WhatsApp"], ["WhatsApp", "Ligação", "WhatsApp"], ["WhatsApp", "Ligação", " "], []):
            with self.subTest(canais=ruim), self.assertRaises(b.Recusado):
                b.salvar_padroes(self.con, self.ricardo, **self.form(canais=ruim))

    def test_so_o_administrador(self):
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.salvar_padroes(self.con, self.hebert, **self.form())


class PapeisDaEquipe(Base):
    """Equipe: o acesso de cada pessoa (D11), numa gravação só."""

    def test_mudar_o_acesso(self):
        iza = b.adicionar_membro(self.con, self.ricardo, "Iza", "leitura")
        b.salvar_equipe(self.con, self.ricardo, {str(iza): "vendedor", str(self.hebert): "administrador"})
        papel = {m["id"]: m["papel"] for m in b.dados(self.con, self.ricardo)["equipe"]}
        self.assertEqual([papel[iza], papel[self.hebert]], ["vendedor", "administrador"])

    def test_sempre_um_administrador(self):
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.salvar_equipe(self.con, self.ricardo, {str(self.ricardo): "vendedor"})

    def test_um_vendedor_com_pessoas_ou_num_evento_nao_vira_somente_leitura(self):
        with self.assertRaisesRegex(b.Recusado, "Hebert"):  # está no evento
            b.salvar_equipe(self.con, self.ricardo, {str(self.hebert): "leitura"})
        dani = b.novo_lead(self.con, self.hebert, None, {"nome": "Dani", "telefone": "+55 34 99555-6666"})
        self.assertTrue(dani)
        b.configurar_evento(self.con, self.ricardo, self.expo, nome="ExpoZebu 2026", tipo="Feira", situacao="Ativo",
                            local="", inicio="", fim="", vendedores=[self.ricardo], passar={}, destino={},
                            etapas=b.etapas_do_evento(self.con, self.expo), campos=[], dinheiro={})
        with self.assertRaisesRegex(b.Recusado, "Hebert"):  # tem uma pessoa (lead pessoal)
            b.salvar_equipe(self.con, self.ricardo, {str(self.hebert): "leitura"})

    def test_so_o_administrador_e_papel_valido(self):
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.salvar_equipe(self.con, self.hebert, {str(self.hebert): "administrador"})
        for ruim in ({str(self.hebert): "chefe"}, {"99": "vendedor"}, {"x": "vendedor"}):
            with self.subTest(ruim=ruim), self.assertRaises(b.Recusado):
                b.salvar_equipe(self.con, self.ricardo, ruim)

    def test_o_cargo_de_cada_pessoa(self):  # maquete 19.1 (Ricardo, 27/11/2026: "the job title not the actual role")
        b.salvar_equipe(self.con, self.ricardo, {}, {str(self.hebert): "Consultor comercial"})
        cargo = {m["nome"]: m["cargo"] for m in b.dados(self.con, self.ricardo)["equipe"]}
        self.assertEqual(cargo, {"Ricardo Suarez": "", "Hebert": "Consultor comercial"})
        self.assertEqual(b.dados(self.con, self.hebert)["eu"]["cargo"], "Consultor comercial")
        for quem, cargos, trecho in ((self.ricardo, {str(self.hebert): "x" * 81}, "cargo"), (self.ricardo, {"99": "X"}, "Equipe"),
                                     (self.ricardo, {str(self.hebert): 5}, "cargo"), (self.hebert, {str(self.hebert): "Chefe"}, "Administrador")):
            with self.subTest(cargos=cargos), self.assertRaisesRegex(b.Recusado, trecho):
                b.salvar_equipe(self.con, quem, {}, cargos)


class Importar(Base):
    """Importar outra planilha (Q5c, D8, D9, D18; passos 3 e 4 da tela). As colunas já chegam ligadas aos campos."""

    def linhas(self, n, inicio=0):
        return [{"nome": f"Novo {i}", "telefone": f"+57 300 000 {i:04d}"} for i in range(inicio, inicio + n)]

    def importar(self, linhas, simular=False, **opcoes):
        opcoes.setdefault("vendedores", {"modo": "igual", "lista": [self.ricardo, self.hebert]})
        return b.importar(self.con, self.ricardo, self.expo, linhas, simular=simular, **opcoes)

    def test_novos_divididos_igualmente_em_ordem(self):
        rel = self.importar(self.linhas(5), etapa="contatado")
        leads = b.leads_do_evento(self.con, self.expo)
        self.assertEqual([b.vendedor_do_lead(self.con, lead) for lead in leads],
                         [self.ricardo, self.hebert, self.ricardo, self.hebert, self.ricardo])
        self.assertEqual({b.etapa_do_lead(self.con, lead) for lead in leads}, {"contatado"})
        self.assertEqual((rel["linhas"], rel["novos"], rel["recebem_vendedor"]), (5, 5, 5))
        self.assertEqual(rel["total_por_vendedor"], {"Ricardo Suarez": 3, "Hebert": 2})

    def test_a_simulacao_nao_grava_e_diz_o_mesmo_que_a_gravacao(self):
        simulado = self.importar(self.linhas(4), simular=True)
        self.assertEqual(b.leads_do_evento(self.con, self.expo), [])
        self.assertEqual(simulado, self.importar(self.linhas(4)))
        self.assertEqual(len(b.leads_do_evento(self.con, self.expo)), 4)

    def test_todos_para_um_e_pela_coluna(self):
        self.importar(self.linhas(2), vendedores={"modo": "um", "vendedor": self.hebert})
        linhas = [{"nome": "C1", "telefone": "+57 300 111 0001", "vendedor": "hebert"},
                  {"nome": "C2", "telefone": "+57 300 111 0002", "vendedor": ""}]
        rel = self.importar(linhas, vendedores={"modo": "coluna", "vendedor": self.ricardo})
        donos = [b.vendedor_do_lead(self.con, lead) for lead in b.leads_do_evento(self.con, self.expo)]
        self.assertEqual(donos, [self.hebert, self.hebert, self.hebert, self.ricardo])
        self.assertEqual(rel["sem_vendedor_na_coluna"], 1)

    def test_so_o_administrador_importa_e_so_para_vendedores_do_evento(self):
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.importar(self.con, self.hebert, self.expo, self.linhas(1), vendedores={"modo": "um", "vendedor": self.hebert})
        iza = b.adicionar_membro(self.con, self.ricardo, "Iza", "vendedor")
        with self.assertRaisesRegex(b.Recusado, "vendedores deste evento"):
            self.importar(self.linhas(1), vendedores={"modo": "um", "vendedor": iza})
        self.assertEqual(b.leads_do_evento(self.con, self.expo), [])

    def test_quem_ja_tem_vendedor_fica_com_ele_sem_escolha(self):
        feira = b.criar_evento(self.con, self.ricardo, "Megaleite 2026", "Feira", 2026, [self.ricardo, self.hebert])
        b.novo_lead(self.con, self.hebert, feira, {"nome": "Ana", "telefone": "+55 34 99111-2222"})
        rel = self.importar([{"nome": "Ana", "telefone": "5534991112222", "pais": "Brasil"}],
                            vendedores={"modo": "um", "vendedor": self.ricardo})
        self.assertEqual(b.vendedor_do_lead(self.con, b.leads_do_evento(self.con, self.expo)[0]), self.hebert)
        self.assertEqual((rel["ficam_com_vendedor"], rel["recebem_vendedor"]), (1, 0))

    def test_pessoa_de_quem_saiu_da_equipe_passa_a_um_vendedor_disponivel(self):
        iza = b.adicionar_membro(self.con, self.ricardo, "Iza", "vendedor")
        feira = b.criar_evento(self.con, self.ricardo, "ExpoZebu 2024", "Feira", 2024, [self.ricardo, iza])
        b.novo_lead(self.con, iza, feira, {"nome": "Ana", "telefone": "+55 34 99111-2222"})
        # sair_da_equipe sempre passa as pessoas; uma base antiga pode ter alguém que saiu antes dessa regra
        self.con.execute("UPDATE equipe SET ativo = 0 WHERE id = ?", (iza,))
        rel = self.importar([{"nome": "Ana", "telefone": "5534991112222", "pais": "Brasil"}],
                            vendedores={"modo": "um", "vendedor": self.hebert})
        self.assertEqual(b.vendedor_do_lead(self.con, b.leads_do_evento(self.con, self.expo)[0]), self.hebert)
        self.assertEqual(rel["recebem_vendedor"], 1)

    def test_o_lead_pessoal_junta_se_com_o_historico(self):
        dani = b.novo_lead(self.con, self.hebert, None, {"nome": "Dani", "telefone": "+55 34 99555-6666"})
        b.registrar_contato(self.con, self.hebert, dani, {"id": "man-1", "data": "2026-11-20T09:00", "canal": "WhatsApp",
                                                          "direcao": "enviada", "resumo": "Oi"})
        rel = self.importar([{"nome": "Dani", "telefone": "5534995556666", "pais": "Brasil", "empresa": "Fazenda Boa Vista"}])
        self.assertEqual(b.leads_do_evento(self.con, self.expo), [dani])
        self.assertEqual(len(b.contatos_do_lead(self.con, dani)), 1)
        self.assertEqual(b.leads_pessoais(self.con, self.hebert), [])
        self.assertEqual(rel["pessoais_juntados"], 1)

    def test_ja_no_evento_deixar_ou_completar_so_os_vazios(self):
        ana = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222", "pais": "Brasil"})
        linha = [{"nome": "Ana Maria", "telefone": "5534991112222", "ddi": "+55", "pais": "Chile", "email": "ana@fazenda.com"}]
        self.importar(linha)
        self.assertEqual(b.lead(self.con, ana)["email"], "")
        outra = [{**linha[0], "nome": "Ana Maria S."}]  # a mesma lista inteira de novo para (maquete 19.4 C): esta mudou
        rel = self.importar(outra, repetidos="completar")
        self.assertEqual((b.lead(self.con, ana)["nome"], b.lead(self.con, ana)["pais"], b.lead(self.con, ana)["email"]),
                         ("Ana", "Brasil", "ana@fazenda.com"))
        self.assertEqual((rel["ja_no_evento"], rel["completados"], rel["novos"]), (1, 1, 0))

    def test_telefone_invalido_importar_marcado_ou_nao_importar(self):
        linhas = [{"nome": "Curto", "telefone": "+55 123", "email": "curto@x.com"}]
        rel = self.importar(linhas, sem_telefone="nao")
        self.assertEqual((rel["invalidos"], rel["nao_importados"]), (1, 1))
        self.assertEqual(b.leads_do_evento(self.con, self.expo), [])
        self.importar([{**linhas[0], "empresa": "Faz. Curto"}])  # outra lista (maquete 19.4 C: a mesma inteira para)
        self.assertEqual(b.lead(self.con, b.leads_do_evento(self.con, self.expo)[0])["aviso"], "Telefone inválido")

    def test_linha_repetida_entra_uma_vez(self):
        rel = self.importar([{"nome": "A", "telefone": "+57 300 000 0001"}, {"nome": "A", "telefone": "573000000001", "ddi": "+57"}])
        self.assertEqual((rel["novos"], rel["repetidos"]), (1, 1))

    def test_provavel_igual_fica_para_conferir_sem_vendedor(self):
        b.novo_lead(self.con, self.hebert, None, {"nome": "Lead Pessoal 02", "telefone": "+55 34 99555-6666",
                                                  "empresa": "Fazenda Boa Vista"})
        rel = self.importar([{"nome": "lead pessoal  02", "telefone": "+55 34 98888-0000", "empresa": "FAZENDA BOA VISTA"}])
        retido = b.leads_do_evento(self.con, self.expo)[0]
        self.assertIsNone(b.vendedor_do_lead(self.con, retido))
        self.assertEqual((rel["para_conferir"], rel["novos"]), (1, 0))

    def test_telefone_de_uma_pessoa_e_email_de_outra_fica_para_conferir(self):
        b.novo_lead(self.con, self.hebert, None, {"nome": "Ana", "telefone": "+55 34 99111-2222"})
        b.novo_lead(self.con, self.ricardo, None, {"nome": "Bruno", "email": "bruno@x.com"})
        rel = self.importar([{"nome": "?", "telefone": "5534991112222", "pais": "Brasil", "email": "bruno@x.com"}])
        self.assertEqual(rel["para_conferir"], 1)

    def test_evento_arquivado_nao_importa(self):
        b.arquivar_evento(self.con, self.ricardo, self.expo)
        with self.assertRaisesRegex(b.Recusado, "arquivado"):
            self.importar(self.linhas(1))


class Historico(Base):
    """As linhas do histórico do painel do lead, com o texto aprovado (apêndice do desenho)."""

    def textos(self, lead):
        return [h["texto"] for h in b.historico_do_lead(self.con, lead)]

    def test_a_mao_contato_e_etapa(self):
        dani = b.novo_lead(self.con, self.hebert, None, {"nome": "Dani", "telefone": "+55 34 99555-6666",
                                                         "como_chegou": "Indicação"})
        b.registrar_contato(self.con, self.hebert, dani, {"id": "man-1", "data": "2026-11-20T09:00", "canal": "WhatsApp",
                                                          "direcao": "enviada", "resumo": "Primeira mensagem"},
                            etapa="contatado", etapa_vista="nao_contatado")
        self.assertEqual(self.textos(dani), ["Cadastrado à mão por Hebert · como chegou: Indicação",
                                             "Primeira mensagem, por Hebert",
                                             "Etapa: Não contatado → Contatado, por Hebert"])

    def test_a_linha_de_um_contato_diz_qual_contato(self):
        dani = b.novo_lead(self.con, self.hebert, None, {"nome": "Dani", "telefone": "+55 34 99555-6666"})
        b.registrar_contato(self.con, self.hebert, dani, {"id": "man-7", "data": "2026-11-20T09:00", "canal": "WhatsApp",
                                                          "direcao": "enviada", "resumo": "Oi"}, etapa="contatado",
                            etapa_vista="nao_contatado")
        self.assertEqual([h.get("contato") for h in b.historico_do_lead(self.con, dani)], [None, "man-7", None])

    def test_planilha_para_conferir_e_levar(self):
        b.importar(self.con, self.ricardo, self.expo, [{"nome": "Ana", "telefone": "+55 34 99111-2222", "empresa": "Faz"}],
                   vendedores={"modo": "um", "vendedor": self.hebert})
        ana = b.leads_do_evento(self.con, self.expo)[0]
        self.assertEqual(self.textos(ana), ["Entrou pela planilha de ExpoZebu 2026 · vendedor responsável: Hebert"])
        b.importar(self.con, self.ricardo, self.expo, [{"nome": "Ana", "telefone": "+55 34 98888-0000", "empresa": "Faz"}],
                   vendedores={"modo": "um", "vendedor": self.hebert})
        retido = b.leads_do_evento(self.con, self.expo)[1]
        self.assertRegex(self.textos(retido)[0], r"^Entrou pela planilha de \d\d/\d\d · parece Ana: para conferir$")
        dani = b.novo_lead(self.con, self.hebert, None, {"nome": "Dani", "telefone": "+55 34 99555-6666"})
        b.levar_para_evento(self.con, self.hebert, dani, self.expo)
        self.assertEqual(self.textos(dani)[-1], "Levado para ExpoZebu 2026, por Hebert")


class MudarAEtapa(ComAna):
    """"Mudar a etapa" do painel do lead, sem registrar contato: o cadeado e a etapa que a página mostrava (A2-C3)."""

    def test_o_vendedor_muda_a_etapa_sem_registrar_contato(self):
        b.mudar_etapa(self.con, self.hebert, self.ana, "interessado", "nao_contatado")
        self.assertEqual(b.etapa_do_lead(self.con, self.ana), "interessado")
        self.assertEqual(b.contatos_do_lead(self.con, self.ana), [])
        self.assertEqual(b.historico_do_lead(self.con, self.ana)[-1]["texto"],
                         "Etapa: Não contatado → Interessado, por Hebert")

    def test_so_o_vendedor_muda_a_etapa(self):
        with self.assertRaisesRegex(b.Recusado, "Hebert"):
            b.mudar_etapa(self.con, self.ricardo, self.ana, "interessado", "nao_contatado")
        self.assertEqual(b.etapa_do_lead(self.con, self.ana), "nao_contatado")

    def test_etapa_mudada_enquanto_a_ficha_estava_aberta_e_repeticao(self):
        b.mudar_etapa(self.con, self.hebert, self.ana, "contatado", "nao_contatado")
        b.mudar_etapa(self.con, self.hebert, self.ana, "contatado", "nao_contatado")  # a resposta se perdeu: repete
        with self.assertRaisesRegex(b.Recusado, "mudou"):
            b.mudar_etapa(self.con, self.hebert, self.ana, "interessado", "nao_contatado")
        self.assertEqual(b.etapa_do_lead(self.con, self.ana), "contatado")
        self.assertEqual([h["texto"] for h in b.historico_do_lead(self.con, self.ana)][1:],
                         ["Etapa: Não contatado → Contatado, por Hebert"])

    def test_etapa_que_o_evento_nao_tem(self):
        with self.assertRaisesRegex(b.Recusado, "não existe"):
            b.mudar_etapa(self.con, self.hebert, self.ana, "visita", "nao_contatado")
        self.assertEqual(b.etapa_do_lead(self.con, self.ana), "nao_contatado")


class LerOsDados(ComAna):
    """O que a página recebe (D5, D7): o Administrador lê os leads pessoais de todos, o Vendedor só os seus, e Somente
    leitura só os totais; os contatos e o histórico de um lead pessoal que não é seu também não saem."""

    def setUp(self):
        super().setUp()
        self.celia = b.adicionar_membro(self.con, self.ricardo, "Célia", "leitura")
        self.carla = b.novo_lead(self.con, self.hebert, None, {"nome": "Carla", "telefone": "+55 34 99777-8888"})
        self.duda = b.novo_lead(self.con, self.ricardo, None, {"nome": "Duda", "telefone": "+55 34 99666-5555"})
        b.registrar_contato(self.con, self.ricardo, self.duda, self.contato(id="man-duda"), etapa="contatado",
                            etapa_vista="nao_contatado")

    def lidos(self, quem):
        d = b.dados(self.con, quem)
        return {lead["id"] for lead in d["leads"]}, {c["lead_id"] for c in d["interacoes"]}, d

    def test_cada_um_le_os_seus_pessoais_o_administrador_todos(self):
        self.assertEqual(self.lidos(self.ricardo)[0], {self.ana, self.carla, self.duda})
        leads, contatos, _ = self.lidos(self.hebert)
        self.assertEqual((leads, contatos), ({self.ana, self.carla}, set()))

    def test_somente_leitura_le_os_pessoais_so_como_totais(self):
        leads, contatos, d = self.lidos(self.celia)
        self.assertEqual((leads, contatos), ({self.ana}, set()))
        self.assertEqual(d["pessoais_por_etapa"], {"nao_contatado": 1, "contatado": 1})
        self.assertEqual(self.lidos(self.ricardo)[2]["pessoais_por_etapa"], {})

    def test_a_visao_dos_colegas_le_como_somente_leitura_sem_ser_da_equipe(self):
        # os colegas entram pelo Azure, não pela Equipe: a visão lê como Somente leitura (D7: os pessoais só em totais)
        d = b.dados_somente_leitura(self.con)
        self.assertEqual([d["eu"]["papel"], {lead["id"] for lead in d["leads"]}, d["pessoais_por_etapa"]],
                         ["leitura", {self.ana}, {"nao_contatado": 1, "contatado": 1}])
        self.assertEqual({lead["id"] for lead in d["leads"]}, self.lidos(self.celia)[0])

    def test_historico_de_um_pessoal_que_nao_e_seu_e_recusado(self):
        with self.assertRaisesRegex(b.Recusado, "não é seu"):
            b.historico(self.con, self.hebert, self.duda)
        with self.assertRaisesRegex(b.Recusado, "não é seu"):
            b.historico(self.con, self.celia, self.carla)
        self.assertEqual(b.historico(self.con, self.ricardo, self.carla)[0]["texto"], "Cadastrado à mão por Hebert")

    def test_quem_registrou_aparece_como_nas_telas(self):
        with b.escrita(self.con, "lote (Amy)"):  # como o lote diário grava (fatia 7)
            self.con.execute("INSERT INTO interacoes (id, lead_id, data, canal, direcao, resumo, registrado_por) "
                             "VALUES ('wa-1', ?, '2026-11-24T10:00', 'WhatsApp', 'recebida', 'Respondeu', 'Amy')", (self.ana,))
            self.con.execute("INSERT INTO config (chave, valor) VALUES ('atualizadoPor', '\"Amy\"')")
        d = b.dados(self.con, self.ricardo)
        self.assertEqual({c["id"]: c["por"] for c in d["interacoes"]}["wa-1"], "Ricardo Suarez")
        self.assertEqual(d["config"]["atualizadoPor"], "Ricardo Suarez")
        self.assertNotIn("Amy", str(d))

    def test_etapa_desde_vem_da_ultima_mudanca_e_um_lead_da_troca_traz_a_de_hoje(self):
        with b.escrita(self.con, "troca (v1.5.1)"):
            p = self.con.execute("INSERT INTO pessoas (vendedor_id) VALUES (?) RETURNING id", (self.ricardo,)).fetchone()[0]
            self.con.execute("INSERT INTO leads (id, evento_id, pessoa_id, etapa, entrada_por, extras) VALUES "
                             "('T001', ?, ?, 'contatado', 'troca', ?)",
                             (self.expo, p, '{"_v151": {"etapa_desde": "2026-11-20T10:00:00"}}'))
        desde = lambda: {lead["id"]: lead["etapa_desde"] for lead in b.dados(self.con, self.ricardo)["leads"]}  # noqa: E731
        self.assertEqual(desde()["T001"], "2026-11-20T10:00:00")
        b.mudar_etapa(self.con, self.ricardo, "T001", "interessado", "contatado")
        self.assertGreater(desde()["T001"], "2026-11-25")
        self.assertRegex(desde()[self.ana], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")


class PedidoMalFeito(Base):
    """O que vem da página com a forma errada é recusado com o motivo, sem erro interno, e nada é gravado."""

    def test_etapa_sem_cor_e_recusada(self):
        sem_cor = b.etapas_do_evento(self.con, self.expo)
        del sem_cor[0]["cor"]
        with self.assertRaises(b.Recusado):
            b.salvar_etapas(self.con, self.ricardo, self.expo, sem_cor)

    def test_lista_de_vendedores_que_nao_e_lista(self):
        with self.assertRaises(b.Recusado):
            b.importar(self.con, self.ricardo, self.expo, [{"nome": "Ana", "telefone": "+55 34 99111-2222"}],
                       vendedores={"modo": "igual", "lista": 5})
        self.assertEqual(b.leads_do_evento(self.con, self.expo), [])

    def test_evento_so_com_vendedores_da_equipe(self):
        celia = b.adicionar_membro(self.con, self.ricardo, "Célia", "leitura")
        with self.assertRaisesRegex(b.Recusado, "Equipe"):
            b.criar_evento(self.con, self.ricardo, "Feira X", "Feira", 2026, [self.ricardo, celia])
        with self.assertRaises(b.Recusado):
            b.criar_evento(self.con, self.ricardo, "Feira X", "Feira", 2026, self.ricardo)


class ImportarLinhaALinha(Base):
    """Passo 3 da tela (textos aprovados): cada linha da planilha com a sua situação, e as listas "Ver as N"."""

    def test_a_situacao_de_cada_linha(self):
        ana = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"})
        leilao = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2025, [self.ricardo, self.hebert])
        b.novo_lead(self.con, self.hebert, leilao, {"nome": "Caio", "telefone": "+55 34 99222-3333"})
        b.arquivar_evento(self.con, self.ricardo, leilao)
        b.novo_lead(self.con, self.ricardo, None, {"nome": "Duda", "telefone": "+55 34 99666-5555"})
        b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Eva Lima", "telefone": "+55 34 99444-0000", "empresa": "Faz Boa"})
        linhas = [{"nome": "Novo 1", "telefone": "+57 300 000 0001", "pais": "Colômbia"},
                  {"nome": "Ana", "telefone": "5534991112222", "pais": "Brasil"},
                  {"nome": "Sem fone", "telefone": "123", "email": "sf@x.com"},
                  {"nome": "Novo 1 de novo", "telefone": "+57 300 000 0001"},
                  {"nome": "Caio", "telefone": "5534992223333", "pais": "Brasil"},
                  {"nome": "Duda", "telefone": "5534996665555", "pais": "Brasil"},
                  {"nome": "Eva Lima", "telefone": "+55 34 98888-7777", "empresa": "Faz Boa"}]
        rel = b.importar(self.con, self.ricardo, self.expo, linhas, vendedores={"modo": "um", "vendedor": self.ricardo},
                         simular=True)
        d = rel["linhas_detalhe"]
        self.assertEqual([x["situacao"] for x in d], ["Novo", "Já neste evento", "Telefone inválido", "Repetida na planilha",
                                                      "Em outro evento", "Lead pessoal: junta-se", "Para conferir"])
        self.assertEqual([x["linha"] for x in d], [1, 2, 3, 4, 5, 6, 7])
        caio = d[4]
        self.assertEqual((caio["onde"], caio["arquivado"], caio["com"], caio["fica_com"]), ("Leilão Uberaba", True, "Hebert", "Hebert"))
        self.assertEqual((d[5]["onde"], d[5]["fica_com"]), ("Leads pessoais", "Ricardo Suarez"))
        eva = d[6]
        self.assertEqual((eva["parece"], eva["com"], eva["porque"]), ("Eva Lima · ExpoZebu 2026", "Hebert",
                                                                       "mesmo nome e mesma fazenda; outro telefone"))
        self.assertEqual((d[0]["fica_com"], d[0]["pais"]), ("Ricardo Suarez", "Colômbia"))

    def test_campos_novos_do_evento_na_mesma_transacao(self):
        cargo = [{"chave": "cargo", "rotulo": "Cargo", "tipo": "Texto"}]
        linha = [{"nome": "Bia", "telefone": "+55 34 99333-4444", "cargo": "Gerente"}]
        b.importar(self.con, self.ricardo, self.expo, linha, vendedores={"modo": "um", "vendedor": self.ricardo},
                   campos_novos=cargo, simular=True)
        self.assertEqual(self.con.execute("SELECT count(*) FROM campos_evento").fetchone()[0], 0)
        b.importar(self.con, self.ricardo, self.expo, linha, vendedores={"modo": "um", "vendedor": self.ricardo},
                   campos_novos=cargo)
        bia = b.leads_do_evento(self.con, self.expo)[0]
        self.assertEqual(b.campos_do_lead(self.con, bia), {"cargo": "Gerente"})
        with self.assertRaises(b.Recusado):  # um campo novo com a chave de um campo da base
            b.importar(self.con, self.ricardo, self.expo, linha, vendedores={"modo": "um", "vendedor": self.ricardo},
                       campos_novos=[{"chave": "nome", "rotulo": "Nome", "tipo": "Texto"}])


class NovoEventoDaPlanilha(Base):
    """Novo evento (Q5b, textos aprovados): só a partir da planilha; cada lead com o vendedor da coluna, os outros com
    quem cria; telefones inválidos e repetidos não entram; tudo numa transação."""

    def linhas(self):
        return [{"nome": "Leo", "telefone": "+55 34 91000-0001", "vendedor": "Hebert"},
                {"nome": "Mia", "telefone": "+55 34 91000-0002", "vendedor": ""},
                {"nome": "Nil", "telefone": "000", "vendedor": "Hebert"},
                {"nome": "Leo de novo", "telefone": "+55 34 91000-0001"},
                {"nome": "Ana", "telefone": "5534991112222", "pais": "Brasil", "producao": "1200"}]

    def test_simular_e_criar(self):
        b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"})
        campos = [{"chave": "producao", "rotulo": "Produção (litros)", "tipo": "Número"}]
        rel = b.novo_evento_da_planilha(self.con, self.ricardo, "Megaleite 2027", self.linhas(), campos, simular=True)
        self.assertEqual((rel["linhas"], rel["novos"], rel["nao_importados"], rel["repetidos"]), (5, 3, 1, 1))
        self.assertIsNone(self.con.execute("SELECT 1 FROM eventos WHERE nome = 'Megaleite 2027'").fetchone())
        rel = b.novo_evento_da_planilha(self.con, self.ricardo, "Megaleite 2027", self.linhas(), campos)
        ev = self.con.execute("SELECT * FROM eventos WHERE id = ?", (rel["evento"],)).fetchone()
        self.assertEqual((ev["nome"], ev["tipo"], ev["ano"]), ("Megaleite 2027", "Feira", 2027))
        vend = {r[0] for r in self.con.execute("SELECT vendedor_id FROM evento_vendedores WHERE evento_id = ?", (ev["id"],))}
        self.assertEqual(vend, {self.ricardo, self.hebert})
        por_nome = {b.lead(self.con, x)["nome"]: b.vendedor_do_lead(self.con, x) for x in b.leads_do_evento(self.con, ev["id"])}
        self.assertEqual(por_nome, {"Leo": self.hebert, "Mia": self.ricardo, "Ana": self.hebert})  # Ana fica com Hebert (D8)
        self.assertEqual([e["id"] for e in b.etapas_do_evento(self.con, ev["id"])], [e["id"] for e in b.etapas_do_evento(self.con, None)])
        self.assertEqual(b.campos_do_lead(self.con, [x for x in b.leads_do_evento(self.con, ev["id"]) if b.lead(self.con, x)["nome"] == "Ana"][0]),
                         {"producao": "1200"})

    def test_so_o_administrador_e_o_nome_nao_repete(self):
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.novo_evento_da_planilha(self.con, self.hebert, "Megaleite 2027", self.linhas(), [])
        with self.assertRaises((b.Recusado, *b.ERROS_DE_INTEGRIDADE)):
            b.novo_evento_da_planilha(self.con, self.ricardo, "ExpoZebu 2026", self.linhas(), [])
        self.assertEqual(self.con.execute("SELECT count(*) FROM eventos").fetchone()[0], 1)

    def test_os_vendedores_ja_na_criacao(self):  # maquete 19.3 (Ricardo, 27/11/2026: "good to go")
        b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"})
        vex = b.adicionar_membro(self.con, self.ricardo, "Vendedor Exemplo", "vendedor")
        linhas = [{"nome": f"Lead {k}", "telefone": f"+55 34 91000-00{k:02d}"} for k in range(1, 6)]
        linhas.append({"nome": "Ana", "telefone": "5534991112222", "pais": "Brasil"})
        igual = {"vendedores": {"modo": "igual", "lista": [self.ricardo, vex]}, "do_evento": [self.ricardo, vex]}
        rel = b.novo_evento_da_planilha(self.con, self.ricardo, "Megaleite 2027", linhas, [], simular=True, **igual)
        self.assertEqual((rel["novos"], rel["ficam_com_vendedor"], rel["recebem_vendedor"]), (6, 1, 5))
        self.assertEqual(rel["recebem_por_vendedor"], {"Ricardo Suarez": 3, "Vendedor Exemplo": 2})
        ev = b.novo_evento_da_planilha(self.con, self.ricardo, "Megaleite 2027", linhas, [], **igual)["evento"]
        vend = {r[0] for r in self.con.execute("SELECT vendedor_id FROM evento_vendedores WHERE evento_id = ?", (ev,))}
        self.assertEqual(vend, {self.ricardo, vex, self.hebert})  # Hebert fica com Ana (D8), então está no evento
        por_nome = {b.lead(self.con, x)["nome"]: b.vendedor_do_lead(self.con, x) for x in b.leads_do_evento(self.con, ev)}
        self.assertEqual(por_nome["Ana"], self.hebert)
        self.assertEqual(sorted(por_nome[f"Lead {k}"] for k in range(1, 6)), sorted([self.ricardo] * 3 + [vex] * 2))
        um = b.novo_evento_da_planilha(self.con, self.ricardo, "Leilão 2027", [{"nome": "Lead 8", "telefone": "+55 34 91000-0098"}, {"nome": "Lead 9", "telefone": "+55 34 91000-0099"}], [], simular=True,
                                       vendedores={"modo": "um", "vendedor": vex}, do_evento=[vex])
        self.assertEqual(um["recebem_por_vendedor"], {"Vendedor Exemplo": 2})
        celia = b.adicionar_membro(self.con, self.ricardo, "Célia", "leitura")
        for ruim, trecho in (({"vendedores": {"modo": "igual", "lista": [self.ricardo, self.hebert]}, "do_evento": [self.ricardo]}, "vendedores deste evento"),
                             ({"vendedores": {"modo": "um", "vendedor": celia}, "do_evento": [celia]}, "Administrador ou Vendedor"),
                             ({"vendedores": {"modo": "um", "vendedor": vex}, "do_evento": []}, "pelo menos um"),
                             ({"vendedores": {"modo": "um", "vendedor": vex}, "do_evento": ["x"]}, "pelo menos um")):
            with self.subTest(ruim=ruim), self.assertRaisesRegex(b.Recusado, trecho):
                b.novo_evento_da_planilha(self.con, self.ricardo, "Feira Nova 2027", linhas, [], simular=True, **ruim)
        self.assertEqual(self.con.execute("SELECT count(*) FROM eventos").fetchone()[0], 2)



class MesmaListaDuasVezes(Base):
    """Maquete 19.4 (Ricardo, 27/11/2026: A, B e C "good to go"): a mesma lista não entra duas vezes."""

    def lista(self, n=4, inicio=1):
        return [{"nome": f"Lead {k}", "telefone": f"+55 34 92000-{k:04d}", "empresa": f"Fazenda {k}"} for k in range(inicio, inicio + n)]

    def test_a_a_mesma_lista_nao_cria_outro_evento(self):
        ev = b.novo_evento_da_planilha(self.con, self.ricardo, "Megaleite 2027", self.lista(), [])["evento"]
        igual = [{k: f"  {v} " for k, v in linha.items()} for linha in reversed(self.lista())]  # outra ordem, espaços nas pontas
        rel = b.novo_evento_da_planilha(self.con, self.ricardo, "Megaleite 2027 B", igual, [], simular=True)
        self.assertEqual((rel["ja_criou"]["evento"], rel["ja_criou"]["nome"]), (ev, "Megaleite 2027"))
        with self.assertRaisesRegex(b.Recusado, "já criou o evento Megaleite 2027"):
            b.novo_evento_da_planilha(self.con, self.ricardo, "Megaleite 2027 B", igual, [], mesmo_assim=True)
        outra = b.novo_evento_da_planilha(self.con, self.ricardo, "Outra 2027", self.lista(1, 50), [], simular=True)
        self.assertNotIn("ja_criou", outra)

    def test_b_uma_lista_parecida_avisa_e_pede_confirmacao(self):
        b.novo_evento_da_planilha(self.con, self.ricardo, "Megaleite 2027", self.lista(4), [])
        parecida = self.lista(3) + self.lista(1, 90)  # 3 das 4 pessoas já estão em Megaleite 2027 (outro arquivo)
        rel = b.novo_evento_da_planilha(self.con, self.ricardo, "Feira Nova 2027", parecida, [], simular=True)
        self.assertEqual({k: rel["parecida"][k] for k in ("nome", "pessoas", "validos")},
                         {"nome": "Megaleite 2027", "pessoas": 3, "validos": 4})
        with self.assertRaisesRegex(b.Recusado, "3 das 4 pessoas"):
            b.novo_evento_da_planilha(self.con, self.ricardo, "Feira Nova 2027", parecida, [])
        ev = b.novo_evento_da_planilha(self.con, self.ricardo, "Feira Nova 2027", parecida, [], mesmo_assim=True)["evento"]
        self.assertEqual(len(b.leads_do_evento(self.con, ev)), 4)
        metade = self.lista(2) + self.lista(2, 70)  # 2 de 4 em cada evento: não passa da metade
        self.assertNotIn("parecida", b.novo_evento_da_planilha(self.con, self.ricardo, "Outra 2027", metade, [], simular=True))

    def test_c_a_mesma_lista_nao_entra_duas_vezes_no_mesmo_evento(self):
        um = {"modo": "um", "vendedor": self.ricardo}
        b.importar(self.con, self.ricardo, self.expo, self.lista(), vendedores=um)
        rel = b.importar(self.con, self.ricardo, self.expo, self.lista(), vendedores=um, simular=True)
        self.assertEqual(rel["ja_importada"]["nome"], "ExpoZebu 2026")
        with self.assertRaisesRegex(b.Recusado, "já foi importada em ExpoZebu 2026"):
            b.importar(self.con, self.ricardo, self.expo, self.lista(), vendedores=um)
        rel = b.importar(self.con, self.ricardo, self.expo, self.lista(5), vendedores=um)  # a lista atualizada entra
        self.assertEqual((rel["novos"], rel["ja_no_evento"]), (1, 4))
        ev = b.novo_evento_da_planilha(self.con, self.ricardo, "Megaleite 2027", self.lista(3, 30), [])["evento"]
        with self.assertRaisesRegex(b.Recusado, "já foi importada em Megaleite 2027"):  # a lista que criou o evento também
            b.importar(self.con, self.ricardo, ev, self.lista(3, 30), vendedores=um)


class RevisaoFatia8(Base):
    """A revisão da fatia 8 (26/11/2026): o que ela achou na base, cada um com o teste que antes falhava."""

    def test_numero_de_enfeite_e_email_sem_arroba_nao_identificam_ninguem(self):
        b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Mateo", "telefone": "+591 00000000", "email": "-"}, self.ricardo)
        outro = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Outro", "telefone": "+591 0000-0000", "email": "-"})
        self.assertEqual(b.vendedor_do_lead(self.con, outro), self.hebert)  # não virou a pessoa de Mateo
        self.assertIsNone(b.quem_e_a_pessoa(self.con, self.ricardo, {"telefone": "000", "email": "-"}))
        linhas = [{"nome": f"Pessoa {i}", "telefone": f"+55 34 9911{i:05d}", "email": "-"} for i in range(3)]
        rel = b.importar(self.con, self.ricardo, self.expo, linhas, vendedores={"modo": "um", "vendedor": self.ricardo}, simular=True)
        self.assertEqual(rel["novos"], 3)  # nenhuma "Repetida na planilha" por causa do "-"

    def test_o_id_de_um_lead_nunca_volta(self):
        b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Joao Silva", "telefone": "+55 34 99111 0001", "empresa": "Boa Vista"},
                    self.ricardo)
        b.importar(self.con, self.ricardo, self.expo, [{"nome": "João Silva", "telefone": "+55 34 99111 0002", "empresa": "boa vista"}],
                   vendedores={"modo": "um", "vendedor": self.ricardo})
        retido = next(lead for lead in b.leads_do_evento(self.con, self.expo) if b.lead(self.con, lead)["conferir_com"])
        b.decidir_conferir(self.con, self.ricardo, retido, "mesma")  # o retido some: a pessoa já é um lead deste evento
        novo = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Carla", "telefone": "+55 34 99111 0003"})
        self.assertNotEqual(novo, retido)
        self.assertEqual(b.historico_do_lead(self.con, novo)[0]["texto"], "Cadastrado à mão por Hebert")

    def test_um_parecido_aponta_so_para_um_lead_com_pessoa(self):
        b.salvar_campos_evento(self.con, self.ricardo, self.expo, [{"chave": "cidade", "rotulo": "Cidade", "tipo": "Texto"}])
        maria = b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Maria", "telefone": "+55 34 99111 0001", "empresa": "F"},
                            self.ricardo)
        b.importar(self.con, self.ricardo, self.expo, [
            {"nome": "Maria", "telefone": "+55 34 99111 0002", "empresa": "F", "cidade": "Uberaba"},
            {"nome": "Maria", "telefone": "+55 34 99111 0003", "empresa": "", "cidade": "Uberaba"}],
            vendedores={"modo": "um", "vendedor": self.ricardo})
        retidos = [lead for lead in b.leads_do_evento(self.con, self.expo) if b.lead(self.con, lead)["conferir_com"]]
        self.assertTrue(retidos)
        self.assertEqual({b.lead(self.con, lead)["conferir_com"] for lead in retidos}, {maria})
        for lead in retidos:
            b.decidir_conferir(self.con, self.ricardo, lead, "diferente", self.ricardo)

    def test_um_evento_arquivado_nao_muda_por_conferir_nem_situacao(self):
        b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Joao Silva", "telefone": "+55 34 99111 0001", "empresa": "Boa Vista"},
                    self.ricardo)
        b.importar(self.con, self.ricardo, self.expo, [{"nome": "João Silva", "telefone": "+55 34 99111 0002", "empresa": "boa vista"}],
                   vendedores={"modo": "um", "vendedor": self.ricardo})
        retido = next(lead for lead in b.leads_do_evento(self.con, self.expo) if b.lead(self.con, lead)["conferir_com"])
        b.arquivar_evento(self.con, self.ricardo, self.expo)
        with self.assertRaisesRegex(b.Recusado, "arquivado"):
            b.decidir_conferir(self.con, self.ricardo, retido, "mesma")
        with self.assertRaisesRegex(b.Recusado, "arquivado"):
            b.mudar_situacao(self.con, self.ricardo, self.expo, "Encerrado")

    def test_um_registro_que_ja_existe_nao_e_reescrito(self):
        ana = b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, self.ricardo)
        c = {"id": "man-1", "data": "2026-11-25T10:00", "canal": "WhatsApp", "direcao": "enviada", "resumo": "Oi"}
        b.registrar_contato(self.con, self.ricardo, ana, c)
        with self.assertRaisesRegex(b.Recusado, "já existe"):
            b.registrar_contato(self.con, self.ricardo, ana, {**c, "resumo": "Texto trocado"})
        self.assertEqual(b.contatos_do_lead(self.con, ana)[0]["resumo"], "Oi")

    def test_um_vendedor_so_cadastra_nos_eventos_dele(self):
        pago = b.criar_evento(self.con, self.ricardo, "Tráfego pago 2026", "Tráfego pago", 2026, [self.ricardo])
        b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Dani", "telefone": "+55 34 99555-6666"})
        with self.assertRaisesRegex(b.Recusado, "vendedores deste evento"):
            b.novo_lead(self.con, self.hebert, pago, {"nome": "Dani", "telefone": "+55 34 99555-6666"})

    def test_as_quatro_etapas_fixas_ficam_no_grupo_delas(self):
        etapas = b.etapas_do_evento(self.con, self.expo)
        for fixa, grupo in (("nao_contatado", "andamento"), ("fechado", "andamento")):
            ruins = [{**e, "grupo": grupo} if e["id"] == fixa else e for e in etapas]
            with self.subTest(fixa=fixa), self.assertRaisesRegex(b.Recusado, "grupo"):
                b.salvar_etapas(self.con, self.ricardo, self.expo, ruins)

    def test_quem_sai_da_equipe_sai_dos_eventos(self):
        iza = b.adicionar_membro(self.con, self.ricardo, "Iza", "vendedor")
        so_iza = b.criar_evento(self.con, self.ricardo, "Lista Z", "Lista de prospects", 2026, [iza])
        b.novo_lead(self.con, iza, so_iza, {"nome": "Z", "telefone": "+55 34 93333-0000"})
        b.sair_da_equipe(self.con, self.ricardo, self.hebert)
        b.sair_da_equipe(self.con, self.ricardo, iza)
        vendedores = {e["id"]: e["vendedores"] for e in b.dados(self.con, self.ricardo)["eventos"]}
        self.assertEqual([vendedores[self.expo], vendedores[so_iza]], [[self.ricardo], [self.ricardo]])

    def test_entradas_que_nao_servem_sao_recusadas_com_o_motivo(self):
        for vendedores in ([], ["1"], [True]):
            with self.subTest(vendedores=vendedores), self.assertRaises(b.Recusado):
                b.criar_evento(self.con, self.ricardo, "Leilão", "Outro", 2026, vendedores)
        with self.assertRaises(b.Recusado):
            b.salvar_equipe(self.con, self.ricardo, {chr(0xB2): "vendedor"})  # "²": isdigit() o aceitava
        self.assertEqual(b._quem_gravou("Amy "), "Ricardo Suarez")

    def test_o_backup_que_falha_no_meio_nao_deixa_arquivo(self):
        import tempfile
        from datetime import datetime
        import backup_v2
        with tempfile.TemporaryDirectory() as d:
            con, _ = b.criar(Path(d) / "base.sqlite", "Ricardo Suarez")
            con.close()
            antes = backup_v2.contagens
            backup_v2.contagens = lambda con: (_ for _ in ()).throw(OSError("disco cheio"))
            try:
                with self.assertRaises(OSError):
                    backup_v2.fazer_backup(Path(d) / "base.sqlite", d, datetime(2026, 11, 26, 12, 0, 0))
            finally:
                backup_v2.contagens = antes
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["base.sqlite"])

    def test_lead_para_conferir_so_num_evento(self):
        ana = b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, self.ricardo)
        with self.assertRaises(b.Recusado):
            b.lead_para_conferir(self.con, self.ricardo, None, {"nome": "Ana"}, ana)

    def test_a_planilha_de_fora_que_engana_e_recusada(self):
        import io
        import zipfile
        import planilha_xlsx as px
        wb = (b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxml'
              b'formats.org/officeDocument/2006/relationships"><sheets><sheet name="A" r:id="rId1"/></sheets></workbook>')
        rels = (b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
                b'Target="worksheets/sheet1.xml"/></Relationships>')

        def xlsx(sheet, metodo=zipfile.ZIP_DEFLATED):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", metodo) as z:
                z.writestr("xl/workbook.xml", wb)
                z.writestr("xl/_rels/workbook.xml.rels", rels)
                z.writestr("xl/worksheets/sheet1.xml", sheet)
            return buf.getvalue()
        utf16 = ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE w [<!ENTITY a "x">]><worksheet xmlns="http://schemas.'
                 'openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>&a;</t>'
                 '</is></c></row></sheetData></worksheet>').encode("utf-16")
        with self.assertRaises(px.PlanilhaRuim):
            px.ler_xlsx(xlsx(utf16))
        bom = xlsx(b"<worksheet/>")
        errado = bom.replace(b"<worksheet/>", b"<worksheeX/>")  # o CRC não confere mais
        with self.assertRaises(px.PlanilhaRuim):
            px.ler_xlsx(errado)
        muitas = (b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
                  + b"".join(b'<row r="%d"><c r="A%d" t="inlineStr"><is><t>x</t></is></c></row>' % (i, i) for i in range(1, 5010))
                  + b"</sheetData></worksheet>")
        with self.assertRaisesRegex(px.PlanilhaRuim, "passa de"):
            px.ler_xlsx(xlsx(muitas))
        larga = (b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1">'
                 + b'<c t="inlineStr"><is><t>x</t></is></c>' * 30 + b"</row></sheetData></worksheet>")
        antes = px.LIMITE_CELULAS, px.LIMITE_TEXTO
        try:  # os tetos de verdade custam 500 mil células ou 40 MB: a bancada usa tetos pequenos
            for celulas, texto in ((20, antes[1]), (antes[0], 10)):
                px.LIMITE_CELULAS, px.LIMITE_TEXTO = celulas, texto
                with self.subTest(celulas=celulas, texto=texto), self.assertRaisesRegex(px.PlanilhaRuim, "grande demais"):
                    px.ler_xlsx(xlsx(larga))
        finally:
            px.LIMITE_CELULAS, px.LIMITE_TEXTO = antes
        self.assertEqual(px.ler_xlsx(xlsx(larga)), [{"nome": "A", "linhas": [["x"] * 30]}])


class Auditoria21(Base):
    """As correções da Auditoria 21 (26/11/2026), com as escolhas do Ricardo do mesmo dia."""

    def setUp(self):
        super().setUp()
        self.ana = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, self.hebert)
        self.leilao = b.criar_evento(self.con, self.ricardo, "Leilão Uberaba", "Outro", 2026, [self.ricardo, self.hebert])

    def achado(self, **campos):
        p = b.quem_e_a_pessoa(self.con, self.ricardo, campos)
        return p and p["leads"][0]["lead"]

    def importar(self, evento, linhas, **opcoes):
        opcoes.setdefault("vendedores", {"modo": "um", "vendedor": self.ricardo})
        return b.importar(self.con, self.ricardo, evento, linhas, **opcoes)

    def test_o_mesmo_telefone_com_e_sem_ddi_e_uma_pessoa(self):
        """V2-M3: o DDI vem do "+", da coluna DDI ou do país (Ricardo: "a column with the country written down")."""
        largo = "".join(chr(0xFF10 + int(c)) if c.isdigit() else c for c in "+55 34 99111-2222")
        formas = [{"telefone": "(34) 99111-2222", "ddi": "+55"}, {"telefone": "34 99111-2222", "pais": "Brasil"},
                  {"telefone": "034 99111-2222", "pais": "brazil"}, {"telefone": "5534991112222", "pais": "Brasil"},
                  {"telefone": "(34) 99111-2222", "ddi": "+55", "pais": "México"}, {"telefone": largo}]
        for forma in formas:
            with self.subTest(forma=forma):
                self.assertEqual(self.achado(**forma), self.ana)
        rel = self.importar(self.leilao, [{"nome": "Ana", "telefone": "(34) 99111-2222", "pais": "Brasil"}])
        self.assertEqual((rel["ficam_com_vendedor"], rel["recebem_vendedor"]), (1, 0))
        self.assertEqual(b.vendedor_do_lead(self.con, b.leads_do_evento(self.con, self.leilao)[0]), self.hebert)

    def test_o_ddd_55_nao_e_o_ddi(self):
        rs = b.novo_lead(self.con, self.ricardo, self.leilao, {"nome": "Rui", "telefone": "+55 55 99999-1234"}, self.ricardo)
        self.assertEqual(self.achado(telefone="55 99999-1234", pais="Brasil"), rs)
        self.assertEqual(self.achado(telefone="5555999991234", pais="Brasil"), rs)
        self.assertIsNone(self.achado(telefone="+55 99999-1234"))

    def test_um_zero_depois_do_ddi_ou_um_00_antes_dele_e_a_mesma_pessoa(self):
        """V2-M3 na reverificação: o formulário e a importação tiram o zero; o "00" internacional vale o "+"."""
        gil = b.novo_lead(self.con, self.ricardo, self.leilao, {"nome": "Gil", "telefone": "+593 099 123 4567"}, self.ricardo)
        for forma in ({"telefone": "+593 99 123 4567"}, {"telefone": "099 123 4567", "pais": "Ecuador"},
                      {"telefone": "593 099 123 4567", "pais": "Equador"}, {"telefone": "00593 99 123 4567"}):
            with self.subTest(forma=forma):
                self.assertEqual(self.achado(**forma), gil)
        for forma in ({"telefone": "+55 (034) 99111-2222"}, {"telefone": "0055 34 99111-2222", "pais": "Brasil"},
                      {"telefone": "(34) 99111-2222", "ddi": "0055"}):
            with self.subTest(forma=forma):
                self.assertEqual(self.achado(**forma), self.ana)

    def test_telefone_sem_ddi_nem_pais_conhecido_e_invalido(self):
        """Ricardo: "Invalid lead, we cannot be trying to guess that much"."""
        for linha in ({"nome": "Sem país", "telefone": "(34) 99111-2222"},
                      {"nome": "Outro país", "telefone": "(34) 99111-2222", "pais": "Chile"}):
            with self.subTest(linha=linha):
                self.assertIsNone(self.achado(**{k: v for k, v in linha.items() if k != "nome"}))
                rel = self.importar(self.leilao, [linha], simular=True)
                self.assertEqual((rel["invalidos"], rel["ficam_com_vendedor"]), (1, 0))
        self.importar(self.leilao, [{"nome": "Sem país", "telefone": "(34) 99111-2222"}])
        lead = b.leads_do_evento(self.con, self.leilao)[0]
        self.assertEqual(b.lead(self.con, lead)["aviso"], "Telefone inválido")
        self.assertNotEqual(b.lead(self.con, lead)["pessoa_id"], b.lead(self.con, self.ana)["pessoa_id"])

    def test_a_decisao_nao_separa_um_telefone_que_ja_e_de_outra_pessoa(self):
        """V2-m8: o telefone do lead retido foi para outra pessoa enquanto ele esperava."""
        retido = b.lead_para_conferir(self.con, self.ricardo, self.leilao,
                                      {"nome": "Ana", "telefone": "+55 34 98888-7777"}, self.ana)
        b.novo_lead(self.con, self.ricardo, None, {"nome": "Caio", "telefone": "+55 34 98888-7777"})
        for decisao, vendedor in (("diferente", self.ricardo), ("mesma", None)):
            with self.subTest(decisao=decisao), self.assertRaisesRegex(b.Recusado, "já é de outra pessoa: Caio"):
                b.decidir_conferir(self.con, self.ricardo, retido, decisao, vendedor)
        self.assertIsNone(b.vendedor_do_lead(self.con, retido))

    def test_telefone_de_uma_pessoa_e_email_de_outra_ainda_se_decide(self):
        b.novo_lead(self.con, self.ricardo, None, {"nome": "Bruno", "email": "bruno@x.com"})
        self.importar(self.leilao, [{"nome": "?", "telefone": "+55 34 99111-2222", "email": "bruno@x.com"}])
        retido = b.leads_do_evento(self.con, self.leilao)[0]
        with self.assertRaisesRegex(b.Recusado, "já é de outra pessoa"):
            b.decidir_conferir(self.con, self.ricardo, retido, "diferente", self.ricardo)
        b.decidir_conferir(self.con, self.ricardo, retido, "mesma")
        self.assertEqual(b.vendedor_do_lead(self.con, retido), self.hebert)

    def test_mesma_pessoa_no_mesmo_evento_completa_os_campos_vazios(self):
        """V2-m2 (Ricardo: "Yes, fill empty"): nada do lead que fica é apagado."""
        bia = b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Bia", "telefone": "+55 34 99333-4444",
                                                              "empresa": "Fazenda Boa Vista"}, self.ricardo)
        rel = self.importar(self.expo, [{"nome": "Bia", "telefone": "+55 34 97777-0000", "empresa": "Fazenda Boa Vista",
                                         "cidade": "Uberaba", "observacoes": "Quer Nelore", "email": "bia@x.com"}],
                            campos_novos=[{"chave": "cidade", "rotulo": "Cidade", "tipo": "Texto"}])
        self.assertEqual(rel["para_conferir"], 1)
        retido = next(x for x in b.leads_do_evento(self.con, self.expo) if x not in (self.ana, bia))
        b.decidir_conferir(self.con, self.ricardo, retido, "mesma")
        lead = b.lead(self.con, bia)
        self.assertEqual((lead["nome"], lead["telefone"], lead["observacoes"], lead["email"]),
                         ("Bia", "+55 34 99333-4444", "Quer Nelore", "bia@x.com"))
        self.assertEqual(b.campos_do_lead(self.con, bia), {"cidade": "Uberaba"})
        self.assertNotIn(retido, b.leads_do_evento(self.con, self.expo))

    def test_de_um_evento_arquivado_nao_se_passa_o_lead(self):
        """V2-m3 (Ricardo: "Hide it"): arquivado é somente leitura (D2)."""
        b.arquivar_evento(self.con, self.ricardo, self.expo)
        with self.assertRaisesRegex(b.Recusado, "arquivado"):
            b.passar_pessoa(self.con, self.ricardo, self.ana, self.ricardo)
        self.assertEqual(b.vendedor_do_lead(self.con, self.ana), self.hebert)

    def test_um_lead_pessoal_nao_entra_num_trafego_pago_nem_num_encerrado_pela_importacao(self):
        """V2-m4 (Ricardo: "Para conferir"): como em Levar para um evento."""
        dani = b.novo_lead(self.con, self.hebert, None, {"nome": "Dani", "telefone": "+55 34 99555-6666"})
        pago = b.criar_evento(self.con, self.ricardo, "Tráfego pago 2026", "Tráfego pago", 2026, [self.ricardo])
        b.mudar_situacao(self.con, self.ricardo, self.leilao, "Encerrado")
        for evento in (pago, self.leilao):
            with self.subTest(evento=evento):
                rel = self.importar(evento, [{"nome": "Dani", "telefone": "+55 34 99555-6666"}])
                self.assertEqual((rel["para_conferir"], rel["pessoais_juntados"]), (1, 0))
                self.assertEqual(rel["linhas_detalhe"][0]["porque"], "o telefone ou o e-mail é de um lead pessoal")
                self.assertEqual(b.leads_pessoais(self.con, self.hebert), [dani])
                retido = b.leads_do_evento(self.con, evento)[0]
                self.assertEqual(b.lead(self.con, retido)["conferir_com"], dani)
        b.decidir_conferir(self.con, self.ricardo, retido, "mesma")
        self.assertEqual((b.vendedor_do_lead(self.con, retido), b.leads_pessoais(self.con, self.hebert)), (self.hebert, [dani]))

    def test_so_a_retencao_por_lead_pessoal_leva_o_motivo_dela(self):
        """V2-m10 da reverificação: a base marca o motivo (o painel mostra o do V2-m4 só com a marca); um D9 numa Feira
        orgânica, Ativo, cujo parecido é um lead pessoal, não a leva. A decisão tira a marca."""
        motivo = lambda lid: json.loads(b.lead(self.con, lid)["extras"]).get("_conferir")  # noqa: E731
        dani = b.novo_lead(self.con, self.hebert, None, {"nome": "Dani", "telefone": "+55 34 99555-6666", "empresa": "Faz. Sol"})
        feira = b.criar_evento(self.con, self.ricardo, "Feira Orgânica", "Feira", 2026, [self.ricardo, self.hebert])
        self.importar(feira, [{"nome": "Dani", "telefone": "+55 11 99555-6666", "empresa": "Faz. Sol"}])
        d9 = b.leads_do_evento(self.con, feira)[0]
        self.assertEqual((b.lead(self.con, d9)["conferir_com"], motivo(d9)), (dani, None))
        pago = b.criar_evento(self.con, self.ricardo, "Tráfego pago 2026", "Tráfego pago", 2026, [self.ricardo])
        self.importar(pago, [{"nome": "Dani", "telefone": "+55 34 99555-6666"}])
        retido = b.leads_do_evento(self.con, pago)[0]
        self.assertEqual(motivo(retido), "pessoal")
        b.decidir_conferir(self.con, self.ricardo, retido, "mesma")
        self.assertIsNone(motivo(retido))
        eli = b.novo_lead(self.con, self.hebert, None, {"nome": "Eli", "email": "eli@exemplo.com"})
        self.importar(pago, [{"nome": "Eli M.", "email": "eli@exemplo.com"}])
        retido = next(x for x in b.leads_do_evento(self.con, pago) if b.lead(self.con, x)["conferir_com"] == eli)
        b.decidir_conferir(self.con, self.ricardo, retido, "diferente", self.ricardo)
        self.assertIsNone(motivo(retido))
        with self.assertRaisesRegex(b.Recusado, "a chave _conferir não serve"):  # uma chave com _ é da base, não do evento
            b.salvar_campos_evento(self.con, self.ricardo, feira, [{"chave": "_conferir", "rotulo": "X", "tipo": "Texto"}])

    def test_a_planilha_de_fora_nao_toma_a_memoria_nem_o_tempo(self):
        """V2-m1 e V2-m7: o tamanho que o arquivo declara, uma aba listada duas vezes, <si> dentro de <si>, uma
        referência de célula enorme e um orçamento de texto para a planilha toda."""
        import struct
        import time
        import tracemalloc
        import zipfile
        import planilha_xlsx as px
        m = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

        def xlsx(sheet, abas=1, sst=None, sheet2=None):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                lista = "".join(f'<sheet name="A{i}" sheetId="{i + 1}" r:id="rId{1 if sheet2 is None else i + 1}"/>' for i in range(abas))
                z.writestr("xl/workbook.xml", f'<workbook xmlns="{m}" xmlns:r="{r}"><sheets>{lista}</sheets></workbook>')
                rels = "".join(f'<Relationship Id="rId{i}" Type="x" Target="worksheets/sheet{i}.xml"/>' for i in (1, 2))
                z.writestr("xl/_rels/workbook.xml.rels", f'<Relationships xmlns="http://schemas.openxmlformats.org/package/'
                                                         f'2006/relationships">{rels}</Relationships>')
                z.writestr("xl/worksheets/sheet1.xml", sheet)
                if sheet2 is not None:
                    z.writestr("xl/worksheets/sheet2.xml", sheet2)
                if sst is not None:
                    z.writestr("xl/sharedStrings.xml", sst)
            return buf.getvalue()

        def folha(celulas):
            return f'<worksheet xmlns="{m}"><sheetData><row r="1">{celulas}</row></sheetData></worksheet>'

        def mentir(dados, nome, tamanho):  # o cabeçalho diz um tamanho; a parte tem outro
            b2 = bytearray(dados)
            for sig, off_nome, off_tam, off_len in ((b"PK\x01\x02", 46, 24, 28), (b"PK\x03\x04", 30, 22, 26)):
                i = b2.find(sig)
                while i != -1:
                    n = struct.unpack_from("<H", b2, i + off_len)[0]
                    if bytes(b2[i + off_nome:i + off_nome + n]).decode() == nome:
                        struct.pack_into("<I", b2, i + off_tam, tamanho)
                    i = b2.find(sig, i + 4)
            return bytes(b2)

        texto = '<c r="A1" t="inlineStr"><is><t>' + "y" * (16 << 20) + "</t></is></c>"
        mentiroso = mentir(xlsx(folha(texto)), "xl/worksheets/sheet1.xml", 1024)
        antes = px.LIMITE_DESCOMPACTADO, px.LIMITE_TEXTO
        self.addCleanup(lambda: (setattr(px, "LIMITE_DESCOMPACTADO", antes[0]), setattr(px, "LIMITE_TEXTO", antes[1])))
        px.LIMITE_DESCOMPACTADO = 1 << 20
        tracemalloc.start()
        try:
            with self.assertRaises(px.PlanilhaRuim):
                px.ler_xlsx(mentiroso)
            pico = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(pico, 6 << 20)  # o arquivo abre 16 MB; o leitor não passa do limite, diga o cabeçalho o que disser
        px.LIMITE_DESCOMPACTADO = antes[0]
        um = folha('<c r="A1" t="inlineStr"><is><t>x</t></is></c>')
        with self.assertRaisesRegex(px.PlanilhaRuim, "corrompida"):
            px.ler_xlsx(xlsx(um, abas=2))  # duas abas que são a mesma parte
        aninhado = f'<sst xmlns="{m}"><si><t>a</t><si><t>b</t></si></si></sst>'
        self.assertEqual(px.ler_xlsx(xlsx(folha('<c r="A1" t="s"><v>0</v></c>'), sst=aninhado))[0]["linhas"], [["ab"]])
        with self.assertRaisesRegex(px.PlanilhaRuim, "corrompida"):
            px.ler_xlsx(xlsx(folha('<c r="A1" t="s"><v>1</v></c>'), sst=aninhado))  # só os <si> da lista contam
        longa = folha('<c r="' + "A" * 200000 + '1" t="inlineStr"><is><t>x</t></is></c><c r="B1" t="inlineStr"><is><t>y</t></is></c>')
        t0 = time.perf_counter()
        self.assertEqual(px.ler_xlsx(xlsx(longa))[0]["linhas"], [["", "y"]])
        self.assertLess(time.perf_counter() - t0, 1.0)
        px.LIMITE_TEXTO = 50
        trinta = folha('<c r="A1" t="inlineStr"><is><t>' + "z" * 30 + "</t></is></c>")
        self.assertTrue(px.ler_xlsx(xlsx(trinta)))
        for arq in (xlsx(trinta, abas=2, sheet2=trinta), xlsx(um, sst=f'<sst xmlns="{m}"><si><t>{"w" * 60}</t></si></sst>')):
            with self.subTest(), self.assertRaisesRegex(px.PlanilhaRuim, "grande demais"):
                px.ler_xlsx(arq)

    def test_ninguem_tira_o_proprio_acesso_de_administrador(self):
        """V2-m5: sem Ricardo como Administrador, o servidor não abre a base."""
        iza = b.adicionar_membro(self.con, self.ricardo, "Iza", "administrador")
        for papel in ("vendedor", "leitura"):
            with self.subTest(papel=papel), self.assertRaisesRegex(b.Recusado, "próprio acesso"):
                b.salvar_equipe(self.con, self.ricardo, {str(self.ricardo): papel})
        self.assertEqual(b._membro(self.con, self.ricardo)["papel"], "administrador")
        b.salvar_equipe(self.con, self.ricardo, {str(iza): "vendedor"})
        self.assertEqual(b._membro(self.con, iza)["papel"], "vendedor")


class CorrigirErros(ComAna):
    """E7 (Release 2.1; Ricardo, 30/11/2026, maquetes 21 v2): "Editar dados", "Corrigir" e "Anular", sem prazo, com rastro de
    quem corrigiu o quê e quando. Nada se apaga. Os detalhes são dos Administradores; o resto vê só quem corrigiu."""

    def setUp(self):
        super().setUp()
        self.iza = b.adicionar_membro(self.con, self.ricardo, "Iza", "vendedor")
        self.colega = b.adicionar_membro(self.con, self.ricardo, "Colega", "leitura")

    def registrar(self):
        b.registrar_contato(self.con, self.hebert, self.ana, self.contato(), etapa="contatado", etapa_vista="nao_contatado")

    def test_o_vendedor_edita_os_dados_e_fica_em_correcoes(self):
        mudou = b.editar_lead(self.con, self.hebert, self.ana, {"telefone": "+55 34 99111-2223", "empresa": "Fazenda Boa"})
        self.assertEqual(mudou, ["telefone", "empresa"])
        self.assertEqual(b.lead(self.con, self.ana)["telefone"], "+55 34 99111-2223")
        [c] = b.correcoes(self.con, self.ricardo)
        self.assertEqual((c["quem"], c["lead"], c["tipo"]), ("Hebert", self.ana, "Mudou dados"))
        self.assertEqual(c["detalhe"], "Telefone +55 34 99111-2222 → +55 34 99111-2223; Empresa (vazio) → Fazenda Boa")

    def test_nada_mudou_nada_grava(self):
        self.assertEqual(b.editar_lead(self.con, self.hebert, self.ana, {"telefone": "+55 34 99111-2222"}), [])
        self.assertEqual(b.correcoes(self.con, self.ricardo), [])

    def test_quem_edita(self):
        with self.assertRaisesRegex(b.Recusado, "Hebert"):
            b.editar_lead(self.con, self.iza, self.ana, {"empresa": "X"})
        with self.assertRaisesRegex(b.Recusado, "Somente leitura"):
            b.editar_lead(self.con, self.colega, self.ana, {"empresa": "X"})
        self.assertEqual(b.editar_lead(self.con, self.ricardo, self.ana, {"empresa": "X"}), ["empresa"])

    def test_telefone_de_outra_pessoa_e_recusado(self):
        b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Bia", "telefone": "+55 34 99333-4444"}, self.hebert)
        with self.assertRaisesRegex(b.Recusado, "outra pessoa"):
            b.editar_lead(self.con, self.hebert, self.ana, {"telefone": "+55 34 99333-4444"})
        self.assertEqual(b.lead(self.con, self.ana)["telefone"], "+55 34 99111-2222")

    def test_o_telefone_errado_deixa_de_ser_da_pessoa(self):
        b.editar_lead(self.con, self.hebert, self.ana, {"telefone": "+55 34 99111-2223"})
        self.assertIsNone(b.quem_e_a_pessoa(self.con, self.hebert, {"telefone": "+55 34 99111-2222"}))
        self.assertEqual(b.quem_e_a_pessoa(self.con, self.hebert, {"telefone": "+55 34 99111-2223"})["vendedor"], "Hebert")

    def test_evento_arquivado_nao_se_edita(self):
        b.arquivar_evento(self.con, self.ricardo, self.expo)
        with self.assertRaisesRegex(b.Recusado, "arquivado"):
            b.editar_lead(self.con, self.ricardo, self.ana, {"empresa": "X"})

    def test_quem_registrou_corrige_a_qualquer_tempo_e_o_administrador_tambem(self):
        self.registrar()
        novo = {"data": "2026-11-25T10:00", "canal": "WhatsApp", "direcao": "enviada", "resumo": "Mandei o catálogo e a cotação"}
        with self.assertRaisesRegex(b.Recusado, "Hebert"):
            b.corrigir_registro(self.con, self.iza, "man-1", novo)
        b.corrigir_registro(self.con, self.hebert, "man-1", novo)
        self.assertEqual(b.contatos_do_lead(self.con, self.ana)[0]["resumo"], "Mandei o catálogo e a cotação")
        b.corrigir_registro(self.con, self.ricardo, "man-1", {**novo, "canal": "Ligação"})
        self.assertEqual([c["tipo"] for c in b.correcoes(self.con, self.ricardo)], ["Corrigiu um contato"] * 2)

    def test_anular_pede_o_motivo_fica_riscado_e_nao_conta(self):
        self.registrar()
        with self.assertRaisesRegex(b.Recusado, "motivo"):
            b.anular_registro(self.con, self.hebert, "man-1", "  ")
        b.anular_registro(self.con, self.hebert, "man-1", "registrado no lead errado")
        self.assertEqual(b.dados(self.con, self.hebert)["interacoes"], [])
        [h] = [h for h in b.historico(self.con, self.ricardo, self.ana) if h.get("contato") == "man-1"]
        self.assertTrue(h["anulado"])
        self.assertRegex(h["correcao"], r"^Anulado por Hebert em \d\d/\d\d às \d\d:\d\d: registrado no lead errado\.$")
        self.assertEqual(b.lead(self.con, self.ana)["etapa"], "contatado")  # anular não muda a etapa
        with self.assertRaisesRegex(b.Recusado, "anulado"):
            b.corrigir_registro(self.con, self.hebert, "man-1", {"data": "2026-11-25T10:00", "canal": "WhatsApp",
                                                                 "direcao": "enviada", "resumo": "x"})

    def test_o_administrador_ve_o_detalhe_o_resto_so_quem(self):
        self.registrar()
        b.corrigir_registro(self.con, self.hebert, "man-1", {"data": "2026-11-25T10:00", "canal": "WhatsApp",
                                                             "direcao": "enviada", "resumo": "Mandei o catálogo"})
        b.editar_lead(self.con, self.hebert, self.ana, {"empresa": "Fazenda Boa"})
        adm = b.historico(self.con, self.ricardo, self.ana)
        equipe = b.historico(self.con, self.hebert, self.ana)
        [c_adm] = [h for h in adm if h.get("contato") == "man-1"]
        [c_eq] = [h for h in equipe if h.get("contato") == "man-1"]
        self.assertRegex(c_adm["correcao"], r'^Corrigido por Hebert em \d\d/\d\d às \d\d:\d\d\. Antes: "Primeira mensagem" '
                                            r'· WhatsApp, enviada · 25/11\.$')
        self.assertEqual(c_eq["correcao"], "Corrigido por Hebert.")
        self.assertIn("Dados corrigidos por Hebert.", [h["texto"] for h in equipe])
        self.assertTrue(any(re.fullmatch(r"Dados corrigidos por Hebert em \d\d/\d\d às \d\d:\d\d: Empresa \(vazio\) → Fazenda Boa\.",
                                         h["texto"]) for h in adm))

    def test_correcoes_so_para_administrador(self):
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.correcoes(self.con, self.hebert)


class DesfazerLista(Base):
    """E8 (Release 2.1; Ricardo, 30/11/2026, maquete 22 v2): desfazer uma lista que entrou errada. Sai exatamente o que ela
    trouxe; um lead já trabalhado fica; a lista que criou o evento leva o evento junto; tudo fica em Correções."""

    def setUp(self):
        super().setUp()
        self.ana = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+55 34 99111-2222"}, self.hebert)
        self.lista = [{"nome": "Ana", "telefone": "+55 34 99111-2222", "empresa": "Fazenda Boa"},
                      {"nome": "Bia", "telefone": "+55 34 99333-4444"}, {"nome": "Caio", "telefone": "+55 34 99555-6666"}]

    def importar(self):
        b.importar(self.con, self.ricardo, self.expo, self.lista, vendedores={"modo": "um", "vendedor": self.hebert},
                   repetidos="completar")
        [imp] = b.importacoes_do_evento(self.con, self.ricardo, self.expo)
        return imp

    def novo(self, nome):
        return [l for l in b.leads_do_evento(self.con, self.expo) if b.lead(self.con, l)["nome"] == nome][0]

    def test_a_lista_aparece_nas_importacoes_do_evento(self):
        imp = self.importar()
        self.assertEqual((imp["como"], imp["quem"], imp["novos"], imp["completados"], imp["desfeita"]),
                         ("importar", "Ricardo Suarez", 2, 1, ""))

    def test_desfazer_tira_exatamente_o_que_a_lista_trouxe(self):
        imp = self.importar()
        rel = b.desfazer_importacao(self.con, self.ricardo, imp["id"], simular=True)
        self.assertEqual((rel["saem"], rel["pessoas"], rel["completados"], rel["ficam"], rel["evento_sai"]), (2, 2, 1, [], False))
        self.assertEqual(len(b.leads_do_evento(self.con, self.expo)), 3)  # a simulação não grava
        b.desfazer_importacao(self.con, self.ricardo, imp["id"])
        self.assertEqual(b.leads_do_evento(self.con, self.expo), [self.ana])
        self.assertEqual(b.lead(self.con, self.ana)["empresa"], "")
        self.assertIsNone(b.quem_e_a_pessoa(self.con, self.ricardo, {"telefone": "+55 34 99333-4444"}))
        self.assertRegex(b.importacoes_do_evento(self.con, self.ricardo, self.expo)[0]["desfeita"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d")
        [c] = b.correcoes(self.con, self.ricardo)
        self.assertEqual((c["tipo"], c["evento"]), ("Desfez uma lista", self.expo))
        self.assertRegex(c["detalhe"], r"^Lista de \d\d/\d\d às \d\d:\d\d: 2 leads saíram$")

    def test_um_lead_trabalhado_fica_com_o_motivo(self):
        imp = self.importar()
        bia = self.novo("Bia")
        b.registrar_contato(self.con, self.hebert, bia, {"id": "man-9", "data": "2026-11-25T10:00", "canal": "WhatsApp",
                                                        "direcao": "enviada", "resumo": "Oi"})
        rel = b.desfazer_importacao(self.con, self.ricardo, imp["id"])
        self.assertEqual(rel["saem"], 1)
        [fica] = rel["ficam"]
        self.assertEqual(fica["lead"], bia)
        self.assertRegex(fica["motivo"], r"^contato registrado por Hebert em \d\d/\d\d$")
        self.assertEqual(sorted(b.lead(self.con, l)["nome"] for l in b.leads_do_evento(self.con, self.expo)), ["Ana", "Bia"])

    def test_a_lista_que_criou_o_evento_leva_o_evento_e_pode_entrar_de_novo(self):
        rel = b.novo_evento_da_planilha(self.con, self.ricardo, "Megaleite 2027", self.lista[1:], [],
                                        vendedores={"modo": "um", "vendedor": self.hebert}, do_evento=[self.ricardo, self.hebert])
        ev = rel["evento"]
        [imp] = b.importacoes_do_evento(self.con, self.ricardo, ev)
        self.assertEqual(imp["como"], "novo evento")
        sim = b.desfazer_importacao(self.con, self.ricardo, imp["id"], simular=True)
        self.assertTrue(sim["evento_sai"])
        b.desfazer_importacao(self.con, self.ricardo, imp["id"])
        self.assertIsNone(self.con.execute("SELECT 1 FROM eventos WHERE id = ?", (ev,)).fetchone())
        de_novo = b.novo_evento_da_planilha(self.con, self.ricardo, "Megaleite 2027", self.lista[1:], [],
                                            vendedores={"modo": "um", "vendedor": self.hebert}, do_evento=[self.ricardo, self.hebert])
        self.assertEqual(len(b.leads_do_evento(self.con, de_novo["evento"])), 2)

    def test_so_um_administrador_desfaz_e_uma_vez_so(self):
        imp = self.importar()
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.desfazer_importacao(self.con, self.hebert, imp["id"])
        with self.assertRaisesRegex(b.Recusado, "Administrador"):
            b.importacoes_do_evento(self.con, self.hebert, self.expo)
        b.desfazer_importacao(self.con, self.ricardo, imp["id"])
        with self.assertRaisesRegex(b.Recusado, "já foi desfeita"):
            b.desfazer_importacao(self.con, self.ricardo, imp["id"])

    def test_num_evento_arquivado_nao_se_desfaz(self):
        imp = self.importar()
        b.arquivar_evento(self.con, self.ricardo, self.expo)
        with self.assertRaisesRegex(b.Recusado, "arquivado"):
            b.desfazer_importacao(self.con, self.ricardo, imp["id"])


class LoteSoDeQuemCarrega(Base):
    """E4 (Release 2.1; Ricardo, 30/11/2026, read 19:23: "Yes, go with that"): o lote entra por uma rota escondida, só
    pela conta de Ricardo, nem pelos outros Administradores. Quem carrega fica na configuração "lote"; sem ela, ninguém."""

    def definir(self, quem):
        with b.escrita(self.con, "teste"):
            self.con.execute("INSERT INTO config (chave, valor) VALUES ('lote', ?)", (json.dumps({"quem": quem}),))

    def test_sem_a_configuracao_ninguem_carrega(self):
        with self.assertRaisesRegex(b.Recusado, "lote"):
            b.pode_carregar_lote(self.con, self.ricardo)

    def test_so_a_conta_da_configuracao_nem_outro_administrador(self):
        iza = b.adicionar_membro(self.con, self.ricardo, "Iza", "administrador")
        self.definir(self.ricardo)
        b.pode_carregar_lote(self.con, self.ricardo)
        for outro in (iza, self.hebert):
            with self.assertRaisesRegex(b.Recusado, "lote"):
                b.pode_carregar_lote(self.con, outro)


class EmailDaEquipe(Base):
    """Release 2.1 (maquete 19.5, E2): cada pessoa da Equipe tem o e-mail da empresa; é por ele que o app sabe quem
    entrou. Fora da Equipe, ou sem e-mail, não entra ("Sem acesso", maquete 20.1)."""

    def test_o_email_da_empresa_acha_a_pessoa(self):
        iza = b.adicionar_membro(self.con, self.ricardo, "Iza", "vendedor", email=" Iza@Zebuembryo.com ")
        self.assertEqual(b.membro_pelo_email(self.con, "iza@zebuembryo.com"), iza)
        self.assertEqual(b.membro_pelo_email(self.con, "IZA@zebuembryo.com"), iza)

    def test_sem_email_fora_da_equipe_ou_quem_saiu_nao_entra(self):
        iza = b.adicionar_membro(self.con, self.ricardo, "Iza", "vendedor", email="iza@zebuembryo.com")
        for email in ("ninguem@zebuembryo.com", "", None):
            with self.assertRaisesRegex(b.Recusado, "não está na Equipe"):
                b.membro_pelo_email(self.con, email)
        b.sair_da_equipe(self.con, self.ricardo, iza)
        with self.assertRaisesRegex(b.Recusado, "não está na Equipe"):
            b.membro_pelo_email(self.con, "iza@zebuembryo.com")

    def test_o_acesso_do_dia_fica_na_equipe_uma_vez_por_dia(self):
        """Maquete 20.2 (\"Ainda não entrou\", \"Ativo · entrou hoje\"): o dia do último acesso, gravado uma vez por dia."""
        iza = b.adicionar_membro(self.con, self.ricardo, "Iza", "vendedor", email="iza@zebuembryo.com")
        self.assertIsNone(b._membro_com_acesso(self.con, iza)["ultimo_acesso"])
        b.registrar_acesso(self.con, iza)
        hoje = b.datetime.now(b.FUSO_BRASILIA).strftime("%Y-%m-%d")
        self.assertEqual(b._membro_com_acesso(self.con, iza)["ultimo_acesso"], hoje)
        n = self.con.execute("SELECT count(*) FROM alteracoes").fetchone()[0]
        b.registrar_acesso(self.con, iza)
        self.assertEqual(self.con.execute("SELECT count(*) FROM alteracoes").fetchone()[0], n)

    def test_o_email_e_o_acesso_so_para_o_administrador(self):
        """Configurações › Equipe (maquetes 19.5 e 20.2) mostra o e-mail e a situação; só o Administrador os recebe."""
        iza = b.adicionar_membro(self.con, self.ricardo, "Iza", "vendedor", email="iza@zebuembryo.com")
        b.registrar_acesso(self.con, iza)
        [adm] = [m for m in b.dados(self.con, self.ricardo)["equipe"] if m["id"] == iza]
        self.assertEqual(adm["email"], "iza@zebuembryo.com")
        self.assertIsNotNone(adm["ultimo_acesso"])
        [vend] = [m for m in b.dados(self.con, self.hebert)["equipe"] if m["id"] == iza]
        self.assertNotIn("email", vend)
        self.assertNotIn("ultimo_acesso", vend)

    def test_o_email_nao_repete_e_se_muda_na_equipe(self):
        iza = b.adicionar_membro(self.con, self.ricardo, "Iza", "vendedor", email="iza@zebuembryo.com")
        with self.assertRaisesRegex(b.Recusado, "já está na Equipe"):
            b.adicionar_membro(self.con, self.ricardo, "Outra", "vendedor", email="IZA@zebuembryo.com")
        with self.assertRaisesRegex(b.Recusado, "e-mail"):
            b.adicionar_membro(self.con, self.ricardo, "Outra", "vendedor", email="sem-arroba")
        b.salvar_equipe(self.con, self.ricardo, {}, emails={str(iza): "iza.nova@zebuembryo.com"})
        self.assertEqual(b.membro_pelo_email(self.con, "iza.nova@zebuembryo.com"), iza)
        with self.assertRaisesRegex(b.Recusado, "não está na Equipe"):
            b.membro_pelo_email(self.con, "iza@zebuembryo.com")
        with self.assertRaisesRegex(b.Recusado, "já está na Equipe"):
            b.salvar_equipe(self.con, self.ricardo, {}, emails={str(self.ricardo): "iza.nova@zebuembryo.com"})


# Controles negativos: cada regra é tirada (a função dela vira uma que não confere nada) e os testes dela TÊM de
# falhar. Um teste que passa sem a regra não está testando a regra.
CONTROLES = {
    "cadeado (D8, D11)": ("_so_o_vendedor", lambda *a: None, {
        "test_o_administrador_nao_registra_na_pessoa_de_outro", "test_fica_sem_vendedor_e_nada_se_registra",
        "test_so_o_vendedor_muda_a_etapa"}),
    "só o Administrador (D11)": ("_so_administrador", lambda *a: None, {
        "test_vendedor_nao_passa", "test_so_o_administrador_decide", "test_vendedor_nao_cria_evento_nem_mexe_na_equipe",
        "test_correcoes_so_para_administrador", "test_so_um_administrador_desfaz_e_uma_vez_so"}),
    "Somente leitura (D11)": ("_pode_escrever", lambda *a: None, {"test_somente_leitura_nao_grava_lead"}),
    "a pessoa pelo telefone ou e-mail (D8)": ("_pessoa_dos_contatos", lambda *a: None, {
        "test_lead_a_mao_de_pessoa_conhecida_fica_com_o_vendedor_dela", "test_pessoa_conhecida_pelo_email_tambem",
        "test_contato_novo_entra_na_pessoa", "test_telefone_de_uma_pessoa_e_email_de_outra_e_recusado",
        "test_pessoa_conhecida_nao_ganha_outro_vendedor_a_mao", "test_vendedor_nao_grava_lead_da_pessoa_de_outro",
        "test_mesma_pessoa_em_outro_evento_fica_com_o_vendedor_dela"}),
    "o vendedor de uma pessoa nova (D11)": ("_vendedor_de_pessoa_nova", lambda con, quem, evento, v: v or quem, {
        "test_vendedor_nao_cria_pessoa_nova_para_outro", "test_o_vendedor_de_pessoa_nova_e_do_evento"}),
    "as quatro etapas fixas (D14)": ("ETAPAS_FIXAS", set(), {"test_as_quatro_fixas_nao_saem"}),
    "o destino dos leads de uma etapa que sai (D14)": ("_levar_os_leads", lambda *a: None, {
        "test_tirar_etapa_com_leads_pede_para_onde_vao"}),
    "a etapa existe no evento (D14)": ("_etapa_existe", lambda *a: True, {
        "test_contato_com_etapa_que_o_evento_nao_tem_e_recusado", "test_etapa_que_o_evento_nao_tem"}),
    "a etapa que a página mostrava (A2-C3)": ("_etapa_vista_confere", lambda *a: None, {
        "test_etapa_mudada_enquanto_a_ficha_estava_aberta", "test_etapa_mudada_enquanto_a_ficha_estava_aberta_e_repeticao"}),
    "só registros manuais vêm da página": ("ID_MANUAL", re.compile(r".+"), {"test_o_que_vem_da_pagina_e_conferido"}),
    "evento arquivado é somente leitura (D2)": (
        "_evento_gravavel", lambda con, e: e and con.execute("SELECT * FROM eventos WHERE id = ?", (e,)).fetchone(),
        {"test_evento_arquivado_e_somente_leitura_ate_restaurar", "test_de_um_evento_arquivado_nao_se_passa_o_lead",
         "test_num_evento_arquivado_nao_se_desfaz"}),
    "os campos do evento conferem o valor (Q7)": (
        "_separar_campos", lambda con, ev, c: ({k: v for k, v in c.items() if k in b.CAMPOS_LEAD},
                                               {k: v for k, v in c.items() if k not in b.CAMPOS_LEAD}),
        {"test_valor_que_o_campo_nao_aceita_e_recusado"}),
    "completar só os campos vazios (D18)": ("_completar", lambda *a: True, {
        "test_ja_no_evento_deixar_ou_completar_so_os_vazios"}),
    "telefone inválido na importação": ("_telefone_valido", lambda d: True, {
        "test_telefone_invalido_importar_marcado_ou_nao_importar"}),
    "nome e fazenda comparados sem acento nem maiúscula (D9)": ("_normal", lambda t: t or "", {
        "test_provavel_igual_fica_para_conferir_sem_vendedor"}),
    "os leads pessoais de cada um, na leitura (D5, D7)": (
        "leads_pessoais", lambda con, quem: [r[0] for r in con.execute("SELECT id FROM leads WHERE evento_id IS NULL")], {
            "test_cada_um_le_os_seus_pessoais_o_administrador_todos", "test_somente_leitura_le_os_pessoais_so_como_totais",
            "test_historico_de_um_pessoal_que_nao_e_seu_e_recusado"}),
    "o histórico de um lead pessoal só para quem o vê (D5)": ("_pode_ver", lambda *a: None, {
        "test_historico_de_um_pessoal_que_nao_e_seu_e_recusado"}),
    "quem registrou, como nas telas (v1.3)": ("NA_TELA", {}, {"test_quem_registrou_aparece_como_nas_telas"}),
    "a troca não conta como mudança de etapa": (
        "SQL_ETAPA_DESDE", b.SQL_ETAPA_DESDE.replace("AND autor NOT LIKE 'troca (%' ", ""), {
            "test_etapa_desde_vem_da_ultima_mudanca_e_um_lead_da_troca_traz_a_de_hoje"}),
    "vendedores só da Equipe": ("_vendedor_valido", lambda *a: None, {"test_evento_so_com_vendedores_da_equipe"}),
    "a pessoa uma vez só no evento (D18)": ("_ja_no_evento", lambda *a: None, {
        "test_a_mesma_pessoa_no_mesmo_evento_e_recusada_com_o_motivo", "test_lead_pessoal_de_quem_esta_num_evento_aberto_e_recusado"}),
    "a etapa e a data do lead à mão": ("_data_valida", lambda v, nome: v, {"test_etapa_e_data_do_primeiro_contato"}),
    "quem sai do evento deixa as pessoas com quem fica (D8)": ("_vendedores_do_evento", lambda *a: None, {
        "test_tirar_um_vendedor_passa_as_pessoas_dele_neste_evento", "test_vendedores_da_equipe_e_pelo_menos_um"}),
    "o dinheiro de anúncio só no tráfego pago (D6)": ("_conferir_dinheiro", lambda *a: None, {
        "test_tipo_organico_nao_tem_dinheiro_de_anuncio", "test_dinheiro_de_anuncio_so_no_trafego_pago"}),
    "as datas do evento": ("_dia", lambda v, nome: v or "", {"test_nome_repetido_e_datas_ruins_sao_recusados"}),
    "quem corrige os dados de um lead (E7)": ("_pode_corrigir_lead", lambda *a: None, {"test_quem_edita"}),
    "o telefone novo não é de outra pessoa, o velho sai (E7)": ("_trocar_contatos", lambda *a: None, {
        "test_telefone_de_outra_pessoa_e_recusado", "test_o_telefone_errado_deixa_de_ser_da_pessoa"}),
    "o detalhe da correção só para Administradores (E7)": (
        "_linha_de_contato", lambda c, detalhe, f=b._linha_de_contato: f(c, True),
        {"test_o_administrador_ve_o_detalhe_o_resto_so_quem"}),
    "a faixa de cada lista fica guardada (E8)": ("_guardar_importacao", lambda *a: None, {
        "test_a_lista_aparece_nas_importacoes_do_evento"}),
    "sai exatamente o que a lista trouxe (E8)": (
        "_desfazer", lambda con, imp: {"saem": 0, "pessoas": 0, "completados": 0, "ficam": [], "evento_sai": False},
        {"test_desfazer_tira_exatamente_o_que_a_lista_trouxe", "test_a_lista_que_criou_o_evento_leva_o_evento_e_pode_entrar_de_novo"}),
    "um lead trabalhado fica (E8)": ("_trabalho_depois", lambda *a: None, {"test_um_lead_trabalhado_fica_com_o_motivo"}),
    "só a conta da configuração carrega o lote (E4)": ("pode_carregar_lote", lambda *a: None, {
        "test_sem_a_configuracao_ninguem_carrega", "test_so_a_conta_da_configuracao_nem_outro_administrador"}),
    "quem entra é pelo e-mail na Equipe (2.1, E2)": ("membro_pelo_email", lambda con, email: 1, {
        "test_sem_email_fora_da_equipe_ou_quem_saiu_nao_entra"}),
    "o e-mail da Equipe é válido e de uma pessoa só (2.1)": (
        "_email_da_equipe", lambda con, email, membro=None: (email or "").strip().lower() or None,
        {"test_o_email_nao_repete_e_se_muda_na_equipe"}),
}


def _nomes(suite):
    for t in suite:
        yield from (_nomes(t) if isinstance(t, unittest.TestSuite) else [t._testMethodName])


def rodar_controles():
    tudo_certo = True
    for nome, (funcao, sem_regra, esperados) in CONTROLES.items():
        original = getattr(b, funcao)
        setattr(b, funcao, sem_regra)
        try:
            testes = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
            todos = set(_nomes(testes))
            res = unittest.TextTestRunner(stream=io.StringIO()).run(testes)
        finally:
            setattr(b, funcao, original)
        falharam = {getattr(t, "test_case", t)._testMethodName for t, _ in res.failures + res.errors}  # um subTest: o teste dele
        nao = esperados - falharam
        # Todos falhando prova nada: foi o ensaio que quebrou, não só a regra (30/11/2026, no PostgreSQL)
        quebrou = bool(todos) and falharam >= todos
        print(f"Sem a regra {nome}: {len(falharam)} teste(s) falham" +
              (f". NÃO falharam, e deviam: {', '.join(sorted(nao))}" if nao else
               ". TODOS falham: o ensaio quebrou, não só a regra" if quebrou else ", todos os dela."))
        tudo_certo &= not nao and not quebrou
    print("Controles negativos: OK" if tudo_certo else "Controles negativos: FALHOU")
    return tudo_certo


if __name__ == "__main__":
    for fluxo in (sys.stdout, sys.stderr):  # com -I e a saída capturada, o Python escreveria em cp1252
        fluxo.reconfigure(encoding="utf-8", errors="replace")
    args = [a for a in sys.argv[1:] if a != "--pg"]

    def rodar():
        if args == ["--controles"]:
            return 0 if rodar_controles() else 1
        return 0 if unittest.main(argv=[sys.argv[0]] + args, exit=False).result.wasSuccessful() else 1

    if PG:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import pg_ensaio
        with pg_ensaio.servidor() as uri:
            _pg["uri"] = uri
            codigo = rodar()
    else:
        codigo = rodar()
    sys.exit(codigo)
