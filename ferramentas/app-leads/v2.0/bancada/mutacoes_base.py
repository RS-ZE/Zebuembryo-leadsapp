"""Mutações da base V2.0 (25/11/2026): tira do código uma regra escrita no meio de uma função (que
--controles não alcança) e confere que o teste dela falha. Nada é gravado: o código mudado roda só na memória.
Uso:  python -I -B mutacoes_base.py
"""
import importlib.util
import io
import sys
import types
import unittest
from pathlib import Path

V2 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(V2 / "base"))
spec = importlib.util.spec_from_file_location("testar_base", V2 / "bancada" / "testar_base.py")
tb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tb)
fonte = (V2 / "base" / "base_v2.py").read_text(encoding="utf-8")

MUTACOES = {
    "linha repetida": ("        if chaves & vistos:\n", "        if False:\n", "test_linha_repetida_entra_uma_vez"),
    "lead pessoal junta-se": ("            if pessoal is not None:  #", "            if False:  #",
                              "test_o_lead_pessoal_junta_se_com_o_historico"),
    "simulação desfaz": ("            if simular:\n                raise _Simulacao(relatorio)\n", "",
                         "test_a_simulacao_nao_grava_e_diz_o_mesmo_que_a_gravacao"),
    "fica com o vendedor": ("            vendedor, recebeu = dono[\"vendedor_id\"], not dono[\"ativo\"]\n",
                            "            vendedor, recebeu = dono[\"vendedor_id\"], True\n",
                            "test_quem_ja_tem_vendedor_fica_com_ele_sem_escolha"),
    "um vendedor não vira Somente leitura": ("            if papel == \"leitura\":\n", "            if False:\n",
                                             "test_um_vendedor_com_pessoas_ou_num_evento_nao_vira_somente_leitura"),
    "um canal com contatos fica": ("                if n:\n                    raise Recusado(f\"o canal",
                                   "                if False:\n                    raise Recusado(f\"o canal",
                                   "test_canais_um_canal_com_contatos_fica"),
    "o prazo de atenção antes do de atraso": ("                or prazos[\"atencaoDias\"] >= prazos[\"atrasoDias\"]):", "):",
                                              "test_prazos"),
    "o ano segue o início": ("int(inicio[:4]) if inicio else atual[\"ano\"]", "atual[\"ano\"]",
                             "test_nome_tipo_situacao_local_e_datas_o_ano_segue_o_inicio"),
    "sem outro vendedor no evento, o Administrador (D3, maquete 11)": (
        "                    candidatos = {quem}", "                    raise Recusado(\"ninguém\")",
        "test_so_o_administrador_e_num_evento_sem_outro_vendedor_fica_com_o_administrador"),
    "o Administrador não sai da Equipe por ali": ("        if saindo[\"papel\"] == \"administrador\":", "        if False:",
                                                   "test_so_o_administrador_e_num_evento_sem_outro_vendedor_fica_com_o_administrador"),
    # A Auditoria 21 (26/11/2026), com as escolhas do Ricardo
    "sem DDI, o telefone não é de ninguém (V2-M3)": ("    if not ddi:\n        return \"\"\n", "",
                                                     "test_telefone_sem_ddi_nem_pais_conhecido_e_invalido"),
    "o DDI pelo país (V2-M3)": ("DDI_DO_PAIS.get(_normal(campos.get(\"pais\")), \"\")", "\"\"",
                                "test_o_mesmo_telefone_com_e_sem_ddi_e_uma_pessoa"),
    "um número que já traz o DDI (V2-M3)": ("    if d.startswith(ddi) and len(d) > NACIONAL_MAX.get(ddi, 10):\n",
                                            "    if False:\n", "test_o_mesmo_telefone_com_e_sem_ddi_e_uma_pessoa"),
    "o DDD 55 não é o DDI (V2-M3)": ("NACIONAL_MAX = {\"55\": 11,", "NACIONAL_MAX = {\"55\": 9,", "test_o_ddd_55_nao_e_o_ddi"),
    "o zero na frente do número (V2-M3)": ("return ddi + d.lstrip(\"0\")", "return ddi + d",
                                           "test_o_mesmo_telefone_com_e_sem_ddi_e_uma_pessoa"),
    # A reverificação da Auditoria 21: o zero depois do DDI e o "00" internacional
    "o zero logo depois do DDI (V2-M3)": ("d[len(ddi):].lstrip(\"0\") if ddi else d", "d[len(ddi):] if ddi else d",
                                          "test_um_zero_depois_do_ddi_ou_um_00_antes_dele_e_a_mesma_pessoa"),
    "o 00 internacional vale o + (V2-M3)": (
        "    if not t.startswith(\"+\") and d.startswith(\"00\") and _ddi_no_inicio(d[2:]):\n", "    if False:\n",
        "test_um_zero_depois_do_ddi_ou_um_00_antes_dele_e_a_mesma_pessoa"),
    "o 00 na coluna DDI (V2-M3)": ("_digitos(campos.get(\"ddi\")).lstrip(\"0\")", "_digitos(campos.get(\"ddi\"))",
                                   "test_um_zero_depois_do_ddi_ou_um_00_antes_dele_e_a_mesma_pessoa"),
    "um número que já traz o DDI perde o zero (V2-M3)": ("        d = d[len(ddi):]  # já traz o DDI, sem o \"+\"\n",
                                                        "        return d\n",
                                                        "test_um_zero_depois_do_ddi_ou_um_00_antes_dele_e_a_mesma_pessoa"),
    "a marca da retenção por lead pessoal (V2-m10)": ("{**proprios, \"_conferir\": \"pessoal\"}", "proprios",
                                                      "test_so_a_retencao_por_lead_pessoal_leva_o_motivo_dela"),
    "Mesma pessoa tira a marca (V2-m10)": (
        "                con.execute(\"UPDATE leads SET pessoa_id = ?, conferir_com = NULL, extras = json_remove(extras, '$._conferir') \"",
        "                con.execute(\"UPDATE leads SET pessoa_id = ?, conferir_com = NULL, extras = extras \"",
        "test_so_a_retencao_por_lead_pessoal_leva_o_motivo_dela"),
    "Outra pessoa tira a marca (V2-m10)": (
        "            con.execute(\"UPDATE leads SET pessoa_id = ?, conferir_com = NULL, extras = json_remove(extras, '$._conferir') \"\n                        \"WHERE",
        "            con.execute(\"UPDATE leads SET pessoa_id = ?, conferir_com = NULL, extras = extras \"\n                        \"WHERE",
        "test_so_a_retencao_por_lead_pessoal_leva_o_motivo_dela"),
    "uma chave com _ é da base (V2-m10)": ("r\"[a-z0-9][a-z0-9_]{0,39}\"", "r\"[a-z0-9_]{1,40}\"",
                                          "test_so_a_retencao_por_lead_pessoal_leva_o_motivo_dela"),
    # Fatia 9b (maquete 19.3): os vendedores já no Novo evento
    "Novo evento usa a escolha de quem fica com os leads (19.3)": (
        "            rel = _importar(con, quem, eid, linhas, vendedores, \"nao_contatado\", \"deixar\", \"nao\")",
        "            rel = _importar(con, quem, eid, linhas, {\"modo\": \"coluna\", \"vendedor\": quem}, \"nao_contatado\", \"deixar\", \"nao\")",
        "test_os_vendedores_ja_na_criacao"),
    "os vendedores escolhidos do evento novo (19.3)": ("escolhidos = [quem] if do_evento is None else do_evento", "escolhidos = [quem]",
                                                       "test_os_vendedores_ja_na_criacao"),
    # Fatia 9c (maquete 19.4): a mesma lista não entra duas vezes
    "A: a mesma lista não cria outro evento (19.4)": ("            if criou and not simular:  # maquete 19.4 A: sem \"mesmo assim\"", "            if False:",
        "test_a_a_mesma_lista_nao_cria_outro_evento"),
    "B: a lista parecida pede confirmação (19.4)": ("            if parecida and mesmo_assim is not True:  # maquete 19.4 B", "            if False:",
        "test_b_uma_lista_parecida_avisa_e_pede_confirmacao"),
    "B: mais da metade, não a metade (19.4)": ("2 * r[\"n\"] > validos", "2 * r[\"n\"] >= validos",
        "test_b_uma_lista_parecida_avisa_e_pede_confirmacao"),
    "C: a mesma lista no mesmo evento (19.4)": ("            if ja and not simular:  # maquete 19.4 C", "            if False:",
        "test_c_a_mesma_lista_nao_entra_duas_vezes_no_mesmo_evento"),
    "C: o Importar guarda a impressão (19.4)": ("            _guardar_impressao(con, impressao, evento, \"importar\")", "            pass",
        "test_c_a_mesma_lista_nao_entra_duas_vezes_no_mesmo_evento"),
    "a impressão não depende da ordem (19.4)": ("join(sorted(json.dumps(sorted((normal(k)", "join((json.dumps(sorted((normal(k)",
        "test_a_a_mesma_lista_nao_cria_outro_evento"),
    "a impressão não depende dos espaços (19.4)": ("str(v)).strip().casefold()", "str(v)).casefold()",
        "test_a_a_mesma_lista_nao_cria_outro_evento"),
    "dígitos de largura cheia (N5)": ("t = unicodedata.normalize(\"NFKC\", campos.get(\"telefone\") or \"\").strip()",
                                      "t = (campos.get(\"telefone\") or \"\").strip()",
                                      "test_o_mesmo_telefone_com_e_sem_ddi_e_uma_pessoa"),
    "o telefone de outra pessoa (V2-m8)": ("    if dona is not None and dona != pessoa:\n", "    if False:\n",
                                           "test_a_decisao_nao_separa_um_telefone_que_ja_e_de_outra_pessoa"),
    "Mesma pessoa completa os vazios (V2-m2)": ("                _completar(con, no_evento, ",
                                                "                (lambda *a: None)(con, no_evento, ",
                                                "test_mesma_pessoa_no_mesmo_evento_completa_os_campos_vazios"),
    "um lead pessoal fora do tráfego pago e do encerrado (V2-m4)": (
        "            if pessoal is not None and (ev[\"tipo\"] == \"Tráfego pago\" or ev[\"situacao\"] == \"Encerrado\"):\n",
        "            if False:\n", "test_um_lead_pessoal_nao_entra_num_trafego_pago_nem_num_encerrado_pela_importacao"),
    "o próprio acesso de Administrador (V2-m5)": ("            if membro == quem and papel != \"administrador\":",
                                                  "            if False:", "test_sempre_um_administrador"),
    "passar o lead de um arquivado (V2-m3)": ("        _evento_gravavel(con, r[\"evento_id\"])  # V2-m3",
                                              "        (r[\"evento_id\"])  # V2-m3", "test_de_um_evento_arquivado_nao_se_passa_o_lead"),
}
# O leitor de .xlsx (V2-m1, V2-m7 da Auditoria 21): o teste o importa pelo nome, então a mutação entra em sys.modules
PLANILHA = "test_a_planilha_de_fora_nao_toma_a_memoria_nem_o_tempo"
MUTACOES_PLANILHA = {
    "o tamanho que o arquivo declara (V2-m1)": ("            dados = f.read(orcamento.bytes + 1)\n",
                                                "            dados = f.read()\n", PLANILHA),
    "uma aba listada duas vezes (V2-m7)": ("            if caminho in lidas:", "            if False:", PLANILHA),
    "um <si> dentro de outro (V2-m7)": (" and fundo == 0:", ":", PLANILHA),
    "a referência de célula enorme (V2-m7)": ("    letras = re.match(r\"[A-Z]{0,4}\", ref).group()\n    if len(letras) > 3:\n"
                                              "        return LIMITE_COLUNAS\n", "    letras = re.match(r\"[A-Z]*\", ref).group()\n",
                                              PLANILHA),
    "um orçamento para a planilha toda (V2-m7)": ("            lidas.add(caminho)\n",
                                                  "            lidas.add(caminho)\n            orcamento = _Orcamento()\n", PLANILHA),
    "o texto das strings compartilhadas conta (V2-m7)": ("                orcamento.gastar(\"texto\", len(textos[-1]))\n", "",
                                                         PLANILHA),
}
fonte_px = (V2 / "base" / "planilha_xlsx.py").read_text(encoding="utf-8")
for fluxo in (sys.stdout, sys.stderr):
    fluxo.reconfigure(encoding="utf-8", errors="replace")
ok, base_de_verdade = True, tb.b
for (nome, (velho, novo, teste)), arquivo, texto in (
        [(x, "base_v2", fonte) for x in MUTACOES.items()] + [(x, "planilha_xlsx", fonte_px) for x in MUTACOES_PLANILHA.items()]):
    assert texto.count(velho) == 1, nome
    m = types.ModuleType(arquivo)
    m.__file__ = str(V2 / "base" / f"{arquivo}.py")
    exec(compile(texto.replace(velho, novo), m.__file__, "exec"), m.__dict__)
    antes = sys.modules[arquivo]
    if arquivo == "base_v2":
        tb.b = m
    else:
        tb.b, sys.modules[arquivo] = base_de_verdade, m
    try:
        res = unittest.TextTestRunner(stream=io.StringIO()).run(unittest.defaultTestLoader.loadTestsFromModule(tb))
    finally:
        sys.modules[arquivo] = antes
    falharam = {getattr(t, "test_case", t)._testMethodName for t, _ in res.failures + res.errors}  # um subTest: o teste dele
    print(f"{nome}: {'falha como devia' if teste in falharam else 'NÃO FALHOU'} ({len(falharam)} falham)")
    ok &= teste in falharam
print("Mutações: OK" if ok else "Mutações: FALHOU")
sys.exit(0 if ok else 1)
