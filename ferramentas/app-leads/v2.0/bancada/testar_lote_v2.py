"""Bancada do lote diário na V2.0, costura 6 (26/11/2026).

Cada teste cria uma base nova na memória, com dados inventados. Nunca a base viva.
Uso:  python -I -B testar_lote_v2.py
Controles negativos:  python -I -B testar_lote_v2.py --controles  (tira cada regra; os testes dela têm de falhar)
"""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

V2 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(V2 / "base"))
sys.path.insert(0, str(V2 / "lote"))
import base_v2 as b  # noqa: E402
import aplicar_lote_v2 as lv  # noqa: E402

CARIMBO = "2026-11-26T10:00"


def lote(carimbo=CARIMBO, por="Ricardo Suarez", **secoes):
    return {"por": por, "carimbo": carimbo, **secoes}


def lead_novo(nome, telefone, **mais):
    return {"nome": nome, "telefone": telefone, "ddi": "+55", "pais": "Brasil", "origem": "Tráfego pago", "tipo": "",
            "empresa": "", "email": "", "etapa": "nao_contatado", "descartado": False, "motivoDescarte": "",
            "proximaAcao": "", "proximaAcaoData": "", "observacoes": "", "numOriginal": None, "dataEntrada": "2026-11-25",
            "refOrigem": "", **mais}


def contato(lead, data, direcao="recebida", prefixo="wa", canal="WhatsApp", **mais):
    iid = f"{prefixo}-{lead}-{data.replace('-', '').replace('T', '').replace(':', '')}"
    return iid, {"leadId": lead, "data": data, "canal": canal, "direcao": direcao, "resumo": "Pediu o catálogo",
                 "etapaNova": "", "registradoPor": "Ricardo Suarez", "linha": "Pessoal", **mais}


class Lote(unittest.TestCase):
    """Ricardo (Administrador), Hebert (Vendedor), Célia (Somente leitura); ExpoZebu 2026 com os dois e Tráfego pago
    2026 com Ricardo; Ana (L001) é pessoa de Hebert, Bia (L002) de Ricardo."""

    def setUp(self):
        self.con, self.ricardo = b.criar(":memory:", "Ricardo Suarez")
        self.addCleanup(self.con.close)
        self.hebert = b.adicionar_membro(self.con, self.ricardo, "Hebert", "vendedor")
        self.celia = b.adicionar_membro(self.con, self.ricardo, "Célia", "leitura")
        self.expo = b.criar_evento(self.con, self.ricardo, "ExpoZebu 2026", "Feira", 2026, [self.ricardo, self.hebert])
        self.pago = b.criar_evento(self.con, self.ricardo, "Tráfego pago 2026", "Tráfego pago", 2026, [self.ricardo])
        self.ana = b.novo_lead(self.con, self.hebert, self.expo, {"nome": "Ana", "telefone": "+5534991112222"})
        self.bia = b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Bia", "telefone": "+5534993334444"},
                               self.ricardo, etapa="contatado")

    def gravar(self, l):
        return lv.conferir_e_gravar(self.con, l, simular=False)

    def simular(self, l):
        try:
            lv.conferir_e_gravar(self.con, l, simular=True)
        except lv._Simulacao as s:
            return s.args[0]
        self.fail("a simulação não terminou desfazendo")

    def recusado(self, l, *trechos):
        with self.assertRaises(lv.LoteRecusado) as c:
            self.gravar(l)
        texto = " | ".join(c.exception.erros)
        for t in trechos:
            self.assertIn(t, texto)
        return texto

    def n(self):
        return self.con.execute("SELECT count(*) FROM alteracoes").fetchone()[0]

    def historico(self, lead):
        return [h["texto"] for h in b.historico_do_lead(self.con, lead)]


class OLeadNovo(Lote):
    """D12: o lead novo do lote vai para o tráfego pago do ano, com o vendedor de quem grava, salvo a pessoa conhecida (D8)."""

    def test_vai_para_o_trafego_pago_do_ano_com_ricardo(self):
        self.gravar(lote(leadsNovos={"T001": lead_novo("Caio", "+5562988887777", refOrigem="Anúncio 3", numOriginal=7)}))
        caio = b.lead(self.con, "T001")
        self.assertEqual([caio["evento_id"], b.vendedor_do_lead(self.con, "T001"), caio["entrada_por"], caio["entrada"]],
                         [self.pago, self.ricardo, "lote", "2026-11-25"])
        self.assertEqual(json.loads(caio["extras"]), {"_lote": {"num_original": 7, "ref_origem": "Anúncio 3"}})
        self.assertEqual(self.historico("T001")[0], "Entrou pelo WhatsApp, por Ricardo Suarez")

    def test_pessoa_conhecida_fica_com_o_vendedor_dela_e_a_previa_avisa(self):
        self.recusado(lote(leadsNovos={"T001": lead_novo("Ana", "+5534991112222")}), "L001", "telefoneRepetidoDe")
        _, avisos, _, _ = self.gravar(lote(leadsNovos={"T001": lead_novo("Ana", "+5534991112222", telefoneRepetidoDe=["L001"])}))
        self.assertEqual(b.vendedor_do_lead(self.con, "T001"), self.hebert)
        self.assertTrue(any("é de Hebert" in a for a in avisos), avisos)

    def test_a_pessoa_ja_no_trafego_pago_e_um_lead_so(self):  # D18
        self.gravar(lote(leadsNovos={"T001": lead_novo("Caio", "+5562988887777")}))
        self.recusado(lote(leadsNovos={"T002": lead_novo("Caio", "+5562988887777", telefoneRepetidoDe=["T001"])}),
                      "já é um lead deste evento")

    def test_o_email_de_outra_pessoa_e_recusado(self):
        b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Duda", "telefone": "+5534995556666", "email": "duda@exemplo.com"},
                    self.ricardo)
        self.recusado(lote(leadsNovos={"T001": lead_novo("Eva", "+5562911112222", email="duda@exemplo.com")}), "e-mail")

    def test_so_o_trafego_pago_e_o_ano_dele(self):
        self.recusado(lote(leadsNovos={"T001": lead_novo("Caio", "+5562988887777", origem="Expozebu 2026 - Ricardo")}),
                      "tráfego pago")
        self.recusado(lote(leadsNovos={"T001": lead_novo("Caio", "+5562988887777", origemNova=True)}), "origemNova")
        self.recusado(lote(leadsNovos={"L900": lead_novo("Caio", "+5562988887777")}), "T000")
        b.arquivar_evento(self.con, self.ricardo, self.pago)  # o do ano arquivado: o lote não abre um segundo
        self.recusado(lote(leadsNovos={"T001": lead_novo("Caio", "+5562988887777")}), "Tráfego pago 2026 está arquivado")
        self.assertEqual(self.con.execute("SELECT count(*) FROM eventos WHERE tipo = 'Tráfego pago'").fetchone()[0], 1)

    def test_o_primeiro_lead_do_ano_abre_o_trafego_pago_do_ano(self):  # 4.2: Ricardo, 26/11/2026, "Go for 4.2"
        antes = lv.hoje._limite_futuro
        lv.hoje._limite_futuro = lambda: "2027-12-31T23:59"  # o carimbo de janeiro de 2027, sem esperar janeiro
        self.addCleanup(setattr, lv.hoje, "_limite_futuro", antes)
        janeiro = lote(carimbo="2027-01-04T10:00", leadsNovos={"T001": lead_novo("Caio", "+5562988887777")})
        resumo, avisos, _, _ = self.simular(janeiro)  # a prévia diz antes de gravar, e a simulação não grava
        self.assertTrue(resumo[0].startswith("+ evento Tráfego pago 2027 (novo"), resumo[:2])
        self.assertTrue(any("Tráfego pago 2027 ainda não existe" in a for a in avisos), avisos)
        novo = "SELECT id, tipo, ano FROM eventos WHERE nome = 'Tráfego pago 2027'"
        self.assertIsNone(self.con.execute(novo).fetchone())
        self.recusado({**janeiro, "por": "Hebert"}, "só um Administrador")
        self.assertIsNone(self.con.execute(novo).fetchone())
        self.gravar(janeiro)
        ev = self.con.execute(novo).fetchone()
        self.assertEqual([ev["tipo"], ev["ano"], b.lead(self.con, "T001")["evento_id"], b.vendedor_do_lead(self.con, "T001")],
                         ["Tráfego pago", 2027, ev["id"], self.ricardo])
        self.assertEqual([e["id"] for e in b.etapas_do_evento(self.con, ev["id"])], [e["id"] for e in b.etapas_do_evento(self.con, None)])
        self.assertEqual([r[0] for r in self.con.execute("SELECT vendedor_id FROM evento_vendedores WHERE evento_id = ?", (ev["id"],))],
                         [self.ricardo])
        self.gravar(lote(carimbo="2027-01-05T10:00", leadsNovos={"T002": lead_novo("Gil", "+5562977776666")}))
        self.assertEqual(b.lead(self.con, "T002")["evento_id"], ev["id"])  # o segundo do ano entra no mesmo
        self.assertEqual(self.con.execute("SELECT count(*) FROM eventos WHERE tipo = 'Tráfego pago'").fetchone()[0], 2)


class OCadeado(Lote):
    """D8, D11: o lote grava como a pessoa de "por", com o cadeado de todo escritor."""

    def test_por_e_alguem_da_equipe_que_grava(self):
        self.recusado(lote(por="Amy", leadsAlterar={self.bia: {"proximaAcao": "Ligar"}}), "Equipe")
        self.recusado(lote(por="Célia", leadsAlterar={self.bia: {"proximaAcao": "Ligar"}}), "Somente leitura")

    def test_a_pessoa_de_outro_vendedor_nao_se_grava(self):
        iid, c = contato(self.ana, "2026-11-25T09:00")
        self.recusado(lote(interacoesNovas={iid: c}), "é de Hebert")
        self.recusado(lote(leadsAlterar={self.ana: {"proximaAcao": "Ligar"}}), "é de Hebert")
        self.assertEqual(b.contatos_do_lead(self.con, self.ana), [])

    def test_para_conferir_e_arquivado_nao_se_gravam(self):
        retido = b.lead_para_conferir(self.con, self.ricardo, self.expo, {"nome": "Bia", "telefone": "+5534990000000"}, self.bia)
        iid, c = contato(retido, "2026-11-25T09:00")
        self.recusado(lote(interacoesNovas={iid: c}), "Para conferir")
        b.arquivar_evento(self.con, self.ricardo, self.expo)
        iid, c = contato(self.bia, "2026-11-25T09:00")
        self.recusado(lote(interacoesNovas={iid: c}), "arquivado")

    def test_um_vendedor_grava_so_onde_trabalha_e_so_nas_pessoas_dele(self):  # como o cadastro à mão (base_v2.novo_lead)
        self.recusado(lote(por="Hebert", leadsNovos={"T001": lead_novo("Caio", "+5562988887777")}), "vendedores deste evento")
        with b.escrita(self.con, "bancada"):
            self.con.execute("INSERT INTO evento_vendedores (evento_id, vendedor_id) VALUES (?, ?)", (self.pago, self.hebert))
        self.recusado(lote(por="Hebert", leadsNovos={"T001": lead_novo("Bia", "+5534993334444", telefoneRepetidoDe=[self.bia])}),
                      "Só Ricardo Suarez cadastra")
        self.gravar(lote(por="Hebert", leadsNovos={"T001": lead_novo("Caio", "+5562988887777")}))
        self.assertEqual(b.vendedor_do_lead(self.con, "T001"), self.hebert)

    def test_o_mesmo_email_em_dois_leads_novos_do_lote_e_recusado(self):
        self.recusado(lote(leadsNovos={"T001": lead_novo("Caio", "+5562988887777", email="caio@exemplo.com"),
                                       "T002": lead_novo("Gil", "+5562977776666", email="CAIO@exemplo.com")}),
                      "o e-mail é o do lead novo T001")

    def test_registrado_por_e_amy_ricardo_ou_quem_grava(self):  # nenhum outro nome chega ao histórico
        iid, c = contato(self.bia, "2026-11-25T09:00", registradoPor="Outro")
        self.recusado(lote(interacoesNovas={iid: c}), "registradoPor")
        novas = dict(contato(self.bia, f"2026-11-25T09:0{i}", registradoPor=q)
                     for i, q in enumerate(("Amy", "Ricardo", "Ricardo Suarez")))
        self.gravar(lote(interacoesNovas=novas))
        self.assertEqual(len(b.contatos_do_lead(self.con, self.bia)), 3)

    def test_tudo_ou_nada(self):
        iid, c = contato(self.ana, "2026-11-25T09:00")
        n0 = self.n()
        self.recusado(lote(leadsNovos={"T001": lead_novo("Caio", "+5562988887777")}, interacoesNovas={iid: c}))
        self.assertEqual(self.n(), n0)


class Contatos(Lote):
    """Os contatos do lote diário (wa-, lig-, nota-), a etapa do lead e o histórico, como no lote de hoje."""

    def test_contato_com_etapa_muda_a_etapa_e_o_historico_diz_ricardo(self):
        iid, c = contato(self.bia, "2026-11-25T09:00", etapaNova="interessado")
        self.gravar(lote(interacoesNovas={iid: c}))
        self.assertEqual(b.etapa_do_lead(self.con, self.bia), "interessado")
        h = self.historico(self.bia)
        self.assertIn("Etapa: Contatado → Interessado, por Ricardo Suarez", h)
        self.assertIn("Pediu o catálogo, por Ricardo Suarez", h)
        self.assertFalse([x for x in h if "Amy" in x or "lote" in x], h)

    def test_a_etapa_e_a_do_evento_do_lead(self):  # D14
        etapas = b.etapas_do_evento(self.con, self.expo) + [
            {"id": "visita", "nome": "Visita", "cor": "#123456", "grupo": "oportunidade", "descricao": ""}]
        b.salvar_etapas(self.con, self.ricardo, self.expo, etapas)
        iid, c = contato(self.bia, "2026-11-25T09:00", etapaNova="visita")
        self.gravar(lote(interacoesNovas={iid: c}))
        self.gravar(lote(leadsNovos={"T001": lead_novo("Caio", "+5562988887777")}))
        iid, c = contato("T001", "2026-11-25T10:00", etapaNova="visita")
        self.recusado(lote(interacoesNovas={iid: c}), "visita")

    def test_o_identificador_confere_com_o_lead_a_data_e_o_canal(self):
        iid, c = contato(self.bia, "2026-11-25T09:00")
        self.recusado(lote(interacoesNovas={iid.replace("0900", "0901"): c}), "data do identificador")
        self.recusado(lote(interacoesNovas={"lig" + iid[2:]: c}), "prefixo")
        self.recusado(lote(interacoesNovas={iid: {**c, "leadId": "L001"}}), "identificador é do lead")

    def test_uma_nota_e_enviada_e_sem_linha(self):
        iid, c = contato(self.bia, "2026-11-25T09:00", prefixo="nota", canal="Nota", direcao="enviada", linha="")
        b.salvar_padroes(self.con, self.ricardo, etapas=b.etapas_do_evento(self.con, None), destino={},
                         prazos={"atencaoDias": 7, "atrasoDias": 14}, canais=["WhatsApp", "E-mail", "Ligação", "Presencial", "Nota"])
        self.recusado(lote(interacoesNovas={iid: {**c, "direcao": "recebida"}}), "nota")
        self.gravar(lote(interacoesNovas={iid: c}))
        self.assertEqual(b.contatos_do_lead(self.con, self.bia)[0]["canal"], "Nota")

    def test_a_correcao_de_data_leva_o_identificador(self):  # A2-M4, como hoje
        iid, c = contato(self.bia, "2026-11-25T09:00")
        self.gravar(lote(interacoesNovas={iid: c}))
        self.gravar(lote(interacoesCorrigir={iid: {"data": "2026-11-25T09:30", "resumo": "Pediu o catálogo e o preço"}}))
        [r] = b.contatos_do_lead(self.con, self.bia)
        self.assertEqual([r["id"], r["data"], r["resumo"]], [iid.replace("0900", "0930"), "2026-11-25T09:30", "Pediu o catálogo e o preço"])

    def test_um_registro_do_app_so_passa_a_nota(self):
        b.registrar_contato(self.con, self.ricardo, self.bia, {"id": "man-L002-1", "data": "2026-11-25T09:00", "canal": "WhatsApp",
                                                              "direcao": "enviada", "resumo": "Oi"})
        self.recusado(lote(interacoesCorrigir={"man-L002-1": {"resumo": "Olá"}}), "registro manual")

    def test_telefone_email_e_origem_nao_mudam_pelo_lote(self):
        for campo, valor in (("telefone", "+5534990001111"), ("email", "bia@exemplo.com"), ("origem", "Tráfego pago")):
            with self.subTest(campo=campo):
                self.recusado(lote(leadsAlterar={self.bia: {campo: valor}}), campo)

    def test_o_lead_alterado(self):
        self.gravar(lote(leadsAlterar={self.bia: {"proximaAcao": "Enviar proposta", "proximaAcaoData": "2026-11-28",
                                                  "observacoes": "Quer 20 embriões"}}))
        bia = b.lead(self.con, self.bia)
        self.assertEqual([bia["proxima_acao"], bia["proxima_acao_data"], bia["observacoes"]],
                         ["Enviar proposta", "2026-11-28", "Quer 20 embriões"])


class OCarimboEASimulacao(Lote):
    """Como hoje: os lotes entram em ordem, e a simulação é a gravação desfeita."""

    def test_a_simulacao_nao_grava_e_diz_o_mesmo_que_a_gravacao(self):
        iid, c = contato(self.bia, "2026-11-25T09:00", etapaNova="interessado")
        l = lote(leadsNovos={"T001": lead_novo("Caio", "+5562988887777")}, interacoesNovas={iid: c},
                 leadsAlterar={self.bia: {"proximaAcao": "Ligar"}})
        n0 = self.n()
        sim = self.simular(l)
        self.assertEqual(self.n(), n0)
        self.assertEqual(self.gravar(l), sim)

    def test_o_carimbo_entra_em_ordem_e_fica_na_base(self):
        self.gravar(lote(leadsAlterar={self.bia: {"proximaAcao": "Ligar"}}))
        config = b.dados(self.con, self.ricardo)["config"]
        self.assertEqual([config["ultimaAtualizacao"], config["atualizadoPor"]], [CARIMBO, "Ricardo Suarez"])
        self.recusado(lote(carimbo="2026-11-25T10:00", leadsAlterar={self.bia: {"proximaAcao": "Ligar"}}), "em ordem")

    def test_a_previa_fica_ao_lado_do_lote(self):
        with tempfile.TemporaryDirectory() as d:
            banco, arq = Path(d) / "base.sqlite", Path(d) / "lote-2026-11-26-01.json"
            con, r = b.criar(banco, "Ricardo Suarez")
            b.criar_evento(con, r, "Tráfego pago 2026", "Tráfego pago", 2026, [r])
            con.close()
            arq.write_text(json.dumps(lote(leadsNovos={"T001": lead_novo("Caio", "+5562988887777")}), ensure_ascii=False),
                           encoding="utf-8")
            saida = []
            self.assertFalse(lv.processar(banco, arq, aplicar=False, saida=saida.append))
            self.assertTrue((Path(d) / "lote-2026-11-26-01.simulacao.txt").exists())
            con = b.conectar(banco)
            self.assertEqual(con.execute("SELECT count(*) FROM leads").fetchone()[0], 0)
            con.close()
            self.assertTrue(lv.processar(banco, arq, aplicar=True, saida=saida.append))
            self.assertTrue((Path(d) / "lote-2026-11-26-01.gravado.txt").exists())


class Auditoria21Lote(Lote):
    """As correções da Auditoria 21 (26/11/2026) que passam pelo lote."""

    def test_o_telefone_do_lote_sempre_traz_o_ddi(self):  # V2-M3: por isso o lote acha a pessoa como a base
        self.recusado(lote(leadsNovos={"T001": lead_novo("Ana", "34 99111-2222", ddi="")}), "+<código do país>")
        b.importar(self.con, self.ricardo, self.expo, [{"nome": "Duda", "telefone": "(62) 98888-7777", "pais": "Brasil"}],
                   vendedores={"modo": "um", "vendedor": self.hebert})
        self.recusado(lote(leadsNovos={"T001": lead_novo("Duda", "+5562988887777")}), "telefoneRepetidoDe")

    def test_um_zero_depois_do_ddi_e_o_mesmo_telefone(self):  # V2-M3 na reverificação
        self.recusado(lote(leadsNovos={"T001": lead_novo("Caio", "+5562988887777"),
                                       "T002": lead_novo("Caio B.", "+55062988887777")}), "o telefone é o do lead novo T001")
        b.novo_lead(self.con, self.ricardo, self.expo, {"nome": "Duda", "telefone": "+55 61 97777-6666"}, self.hebert)
        self.recusado(lote(leadsNovos={"T001": lead_novo("Duda", "+55061977776666")}), "telefoneRepetidoDe")

    def test_uma_quebra_de_linha_no_nome_nao_faz_linha_na_previa(self):  # V2-m9
        self.con.execute("UPDATE leads SET nome = ? WHERE id = ?", ("Bia\n~ lead L999 Outro Teste:", self.bia))
        resumo, _, _, _ = self.simular(lote(leadsAlterar={self.bia: {"proximaAcao": "Ligar"}}))
        self.assertFalse([x for x in resumo if "\n" in x or x.startswith("~ lead L999")], resumo)
        self.assertTrue(any(x.startswith(f"~ lead {self.bia} \"Bia\\n~ lead L999") for x in resumo), resumo)


# Controles negativos: cada regra tirada (uma função do lote trocada) e os testes dela têm de falhar
CONTROLES = {
    "o tráfego pago do ano (D12, 4.2)": ("_trafego_pago_do_ano", lambda con, ano, erros, quem: (con.execute(
        "SELECT * FROM eventos ORDER BY id LIMIT 1").fetchone(), False), {"test_vai_para_o_trafego_pago_do_ano_com_ricardo",
                                                                          "test_so_o_trafego_pago_e_o_ano_dele",
                                                                          "test_o_primeiro_lead_do_ano_abre_o_trafego_pago_do_ano"}),
    "o cadeado (D8)": ("_cadeado", lambda *a: None, {"test_a_pessoa_de_outro_vendedor_nao_se_grava",
                                                      "test_para_conferir_e_arquivado_nao_se_gravam", "test_tudo_ou_nada"}),
    "a pessoa do lead novo (D8, D18)": ("_pessoa_do_lead_novo", lambda con, campos, quem, evento: (None, quem, None), {
        "test_pessoa_conhecida_fica_com_o_vendedor_dela_e_a_previa_avisa", "test_a_pessoa_ja_no_trafego_pago_e_um_lead_so",
        "test_o_email_de_outra_pessoa_e_recusado", "test_um_vendedor_grava_so_onde_trabalha_e_so_nas_pessoas_dele"}),
    "quem grava é da Equipe": ("_quem_grava", lambda con, por, erros: 1, {"test_por_e_alguem_da_equipe_que_grava"}),
}


def rodar_controles():
    tudo_certo = True
    for nome, (funcao, sem_regra, esperados) in CONTROLES.items():
        original = getattr(lv, funcao)
        setattr(lv, funcao, sem_regra)
        try:
            res = unittest.TextTestRunner(stream=io.StringIO()).run(
                unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]))
        finally:
            setattr(lv, funcao, original)
        falharam = {getattr(t, "test_case", t)._testMethodName for t, _ in res.failures + res.errors}
        nao = esperados - falharam
        print(f"Sem a regra {nome}: {len(falharam)} teste(s) falham" +
              (f". NÃO falharam, e deviam: {', '.join(sorted(nao))}" if nao else ", todos os dela."))
        tudo_certo &= not nao
    print("Controles negativos: OK" if tudo_certo else "Controles negativos: FALHOU")
    return tudo_certo


if __name__ == "__main__":
    for fluxo in (sys.stdout, sys.stderr):
        fluxo.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--controles"]:
        sys.exit(0 if rodar_controles() else 1)
    unittest.main()
