"""Lê uma planilha Excel (.xlsx) só com a biblioteca padrão (26/11/2026).

Para "Importar outra planilha" e "Novo evento", passo 1: devolve as abas e as linhas, como texto. Nada é gravado.
O arquivo vem de fora, então: só um .xlsx de verdade, no máximo LIMITE_DESCOMPACTADO bytes aberto (barra uma "bomba
de zip"), nenhuma declaração DOCTYPE ou ENTITY nas partes XML (barra as bombas de XML) e no máximo 5000 leads por aba.
"""
import io
import re
import zipfile
import zlib
import xml.etree.ElementTree as ET

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"
LIMITE_DESCOMPACTADO = 40 * 1024 * 1024
LIMITE_LINHAS = 5001   # o cabeçalho e 5000 leads (base_v2.LIMITE_LINHAS)
LIMITE_COLUNAS = 100
LIMITE_CELULAS = LIMITE_LINHAS * LIMITE_COLUNAS  # uma aba com mais células que isto não é uma lista de leads
LIMITE_TEXTO = 40 * 1024 * 1024  # o texto todo que a leitura devolve (um texto longo repetido em muitas células)


class PlanilhaRuim(ValueError):
    """A planilha não pode ser lida; a mensagem diz o motivo."""


ZIP_RUIM = (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, zlib.error, EOFError, RuntimeError, KeyError)
DECLARACAO = re.compile(rb"<\?xml[^>]*?encoding=[\"']([^\"']*)")


class _Orcamento:
    """O que a planilha toda pode abrir e devolver (V2-m1 e V2-m7 da Auditoria 21): os bytes das partes, o texto (o
    das strings compartilhadas e o das células) e as células, somados em todas as abas."""

    def __init__(self):
        self.bytes, self.texto, self.celulas = LIMITE_DESCOMPACTADO, LIMITE_TEXTO, LIMITE_CELULAS

    def gastar(self, campo, n):
        setattr(self, campo, getattr(self, campo) - n)
        if getattr(self, campo) < 0:
            raise PlanilhaRuim("a planilha é grande demais")


def _parte(z, nome, orcamento):
    """Os bytes de uma parte XML, só em UTF-8 e sem DOCTYPE nem ENTITY (as bombas de XML). Uma parte em outra
    codificação (UTF-16, por exemplo) esconderia o DOCTYPE da conferência: é recusada (a revisão da fatia 8). A parte é
    aberta só até o que resta do orçamento, diga o cabeçalho do arquivo o tamanho que disser (V2-m1)."""
    try:
        with z.open(nome) as f:
            dados = f.read(orcamento.bytes + 1)
    except ZIP_RUIM:
        raise PlanilhaRuim("a planilha está corrompida") from None
    orcamento.gastar("bytes", len(dados))
    m = DECLARACAO.match(dados)
    try:
        dados.decode("utf-8")
    except UnicodeDecodeError:
        raise PlanilhaRuim("a planilha tem uma parte que o app não lê (codificação)") from None
    if b"\x00" in dados or (m and m.group(1).lower() not in (b"utf-8", b"utf8")):
        raise PlanilhaRuim("a planilha tem uma parte que o app não lê (codificação)")
    if b"<!DOCTYPE" in dados.upper() or b"<!ENTITY" in dados.upper():
        raise PlanilhaRuim("a planilha tem uma parte que o app não lê (DOCTYPE)")
    return dados


def _xml(z, nome, orcamento):
    try:
        return ET.fromstring(_parte(z, nome, orcamento))
    except ET.ParseError:
        raise PlanilhaRuim("a planilha está corrompida") from None


def _fluxo(z, nome, orcamento):
    """Os eventos ("start"/"end", elemento) de uma parte grande, lida aos poucos: a memória fica pequena."""
    try:
        yield from ET.iterparse(io.BytesIO(_parte(z, nome, orcamento)), events=("start", "end"))
    except ET.ParseError:
        raise PlanilhaRuim("a planilha está corrompida") from None


def _texto(el):
    """O texto de <si> ou <is>: os <t> diretos e os das partes formatadas (<r><t>)."""
    return "".join(t.text or "" for t in el.iter(M + "t")) if el is not None else ""


def _coluna(ref):
    """"AB12" -> 27 (a coluna, contada de 0). Mais de 3 letras passa da última coluna do Excel (XFD): fica fora, sem
    virar um número enorme letra a letra (V2-m7)."""
    letras = re.match(r"[A-Z]{0,4}", ref).group()
    if len(letras) > 3:
        return LIMITE_COLUNAS
    n = 0
    for ch in letras:
        n = n * 26 + ord(ch) - 64
    return n - 1


def ler_xlsx(conteudo):
    """[{"nome": aba, "linhas": [[texto, ...], ...]}], só as linhas com algum valor, na ordem da planilha."""
    # shortcut: uma data guardada como número do Excel chega como esse número; ligar uma coluna assim a um campo
    # "Data" do evento é recusado pela base (AAAA-MM-DD). Converter pelos estilos da planilha, se isso aparecer.
    try:
        z = zipfile.ZipFile(io.BytesIO(conteudo))
    except ZIP_RUIM:
        raise PlanilhaRuim("o arquivo não é uma planilha Excel (.xlsx)") from None
    with z:
        if sum(i.file_size for i in z.infolist()) > LIMITE_DESCOMPACTADO:
            raise PlanilhaRuim("a planilha é grande demais")
        nomes = set(z.namelist())
        if not {"xl/workbook.xml", "xl/_rels/workbook.xml.rels"} <= nomes:
            raise PlanilhaRuim("o arquivo não é uma planilha Excel (.xlsx)")
        orcamento, textos, pai, fundo = _Orcamento(), [], None, 0
        for ev, el in (_fluxo(z, "xl/sharedStrings.xml", orcamento) if "xl/sharedStrings.xml" in nomes else ()):
            if el.tag == M + "si":
                fundo += 1 if ev == "start" else -1
            if ev == "start" and el.tag == M + "sst":
                pai = el
            elif ev == "end" and el.tag == M + "si" and fundo == 0:  # só os <si> da lista; um <si> dentro de outro, não
                textos.append(_texto(el))
                orcamento.gastar("texto", len(textos[-1]))
                if pai is not None and len(pai) and pai[0] is el:
                    del pai[0]  # o texto já foi guardado: sai da memória (o leitor lê adiante: o lido é o primeiro)
        alvos = {r.get("Id"): r.get("Target", "") for r in _xml(z, "xl/_rels/workbook.xml.rels", orcamento).iter(PR + "Relationship")}
        abas, lidas = [], set()
        for aba in _xml(z, "xl/workbook.xml", orcamento).iter(M + "sheet"):
            alvo = alvos.get(aba.get(R + "id"), "")
            caminho = alvo.lstrip("/") if alvo.startswith("/") else "xl/" + alvo
            if caminho not in nomes:
                continue
            if caminho in lidas:  # duas abas que são a mesma parte: ninguém faz isso no Excel (V2-m7)
                raise PlanilhaRuim("a planilha está corrompida")
            lidas.add(caminho)
            linhas, dados_da_aba, row, valores, col = [], None, None, {}, -1
            for ev, el in _fluxo(z, caminho, orcamento):  # aos poucos: cada célula sai da memória depois de lida
                if ev == "start":
                    if el.tag == M + "sheetData":
                        dados_da_aba = el
                    elif el.tag == M + "row":
                        row, valores, col = el, {}, -1
                    continue
                if el.tag == M + "c" and row is not None:
                    orcamento.gastar("celulas", 1)
                    col = _coluna(el.get("r")) if el.get("r") else col + 1
                    if 0 <= col < LIMITE_COLUNAS:
                        v, tipo = el.find(M + "v"), el.get("t")
                        if tipo == "s":
                            try:
                                valor = textos[int(v.text)]
                            except (AttributeError, ValueError, IndexError):
                                raise PlanilhaRuim("a planilha está corrompida") from None
                        elif tipo == "inlineStr":
                            valor = _texto(el.find(M + "is"))
                        else:
                            valor = v.text if v is not None and v.text else ""
                        valores[col] = valor.strip()
                        orcamento.gastar("texto", len(valores[col]))
                    while len(row) and row[0] is not el and row[0].tag != M + "c":
                        del row[0]  # um elemento que não é célula, já lido
                    if len(row) and row[0] is el:
                        del row[0]  # o leitor lê adiante: a célula lida é a primeira da linha
                elif el.tag == M + "row":
                    if any(valores.values()):
                        linhas.append([valores.get(k, "") for k in range(max(valores) + 1)])
                        if len(linhas) > LIMITE_LINHAS:
                            raise PlanilhaRuim(f"a aba {aba.get('name')} passa de {LIMITE_LINHAS - 1} leads")
                    if dados_da_aba is not None and len(dados_da_aba) and dados_da_aba[0] is el:
                        del dados_da_aba[0]
                    row = None
            if linhas:
                abas.append({"nome": aba.get("name") or "Aba", "linhas": linhas})
        if not abas:
            raise PlanilhaRuim("a planilha não tem nenhuma aba com dados")
        return abas
