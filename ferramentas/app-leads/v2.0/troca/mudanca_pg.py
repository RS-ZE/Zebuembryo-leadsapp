"""A mudança da Release 2.1 para o PostgreSQL, o seu conferidor e a cópia de todo dia (30/11/2026; fatia 11.4).

mover(backup, destino): o backup mais novo da V2.0 (um arquivo SQLite, aberto só para leitura; nunca a base viva) vai
para um esquema VAZIO do PostgreSQL, numa transação só (tudo ou nada): as tabelas, as linhas de cada tabela na ordem das
chaves, os números seguintes de cada tabela depois do maior copiado, e só então os gatilhos do registro de alterações
(senão cada linha copiada iria para o registro como nova). Depois, duas mudanças de propósito, as únicas: o e-mail da
empresa de Ricardo na Equipe (para ele entrar) e a configuração "lote" com a conta dele (E4).
conferir(a, b): tabela por tabela, linha por linha, nas colunas que as duas têm; devolve as diferenças (vazio: iguais).
copiar_de_pg(origem, arquivo): o caminho de volta, para a cópia de todo dia (E5): o PostgreSQL inteiro num arquivo
SQLite no formato da V2.0, que backup_v2.fazer_backup então confere e guarda nos três lugares.

Uso:
  python -I -B mudanca_pg.py mover <backup.sqlite> <postgresql://...> <e-mail de Ricardo>
  python -I -B mudanca_pg.py conferir <backup.sqlite> <postgresql://...>
  python -I -B mudanca_pg.py copiar <postgresql://...> <cópia nova.sqlite>
"""
import json
import sqlite3
import sys
from pathlib import Path

V2 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(V2 / "base"))
import base_v2 as b  # noqa: E402

# A ordem das chaves: quem é apontado entra antes de quem aponta. contexto fica de fora (o esquema já a cria).
ORDEM = ("equipe", "eventos", "campos_evento", "evento_vendedores", "etapas", "pessoas", "contatos", "leads", "sequencias",
         "canais", "interacoes", "config", "alteracoes", "correcoes", "planilhas", "importacoes")
IDENTIDADES = {"equipe": "id", "eventos": "id", "pessoas": "id", "importacoes": "id", "alteracoes": "n", "correcoes": "n"}
SEMPRE = {"alteracoes", "correcoes"}  # identity GENERATED ALWAYS: o número copiado entra com OVERRIDING SYSTEM VALUE
# O que a mudança muda de propósito não é diferença: o e-mail e o acesso na Equipe, e a configuração do lote
IGNORAR = {"equipe": {"email", "ultimo_acesso"}}
CHAVE_LOTE = "lote"


class MudancaRecusada(Exception):
    pass


def _abrir(endereco):
    if b._e_pg(endereco):
        return b.conectar(endereco)
    caminho = Path(endereco)
    if not caminho.is_file():
        raise MudancaRecusada(f"não existe: {caminho}")
    con = sqlite3.connect(f"file:{caminho.resolve().as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _pg(con):
    return getattr(con, "motor", "sqlite") == "pg"


def _tabelas(con):
    if _pg(con):
        return {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()")}
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _colunas(con, tabela):
    if _pg(con):
        return [r[0] for r in con.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() "
                                          f"AND table_name = '{tabela}' ORDER BY ordinal_position")]
    return [r[1] for r in con.execute(f"PRAGMA table_info({tabela})")]


def _copiar(de, para):
    """As linhas de cada tabela de ORDEM que as duas têm, nas colunas que as duas têm (um backup da 2.0 não tem as da 2.1)."""
    tem_de, tem_para = _tabelas(de), _tabelas(para)
    for t in ORDEM:
        if t not in tem_de or t not in tem_para:
            continue
        cols = [c for c in _colunas(de, t) if c in set(_colunas(para, t))]
        linhas = [tuple(r[c] for c in cols) for r in de.execute(f"SELECT {', '.join(cols)} FROM {t}")]
        if t == "leads":  # um lead "Para conferir" aponta para um lead com pessoa: esses entram primeiro
            linhas.sort(key=lambda r: r[cols.index("conferir_com")] is not None)
        if linhas:
            sobre = " OVERRIDING SYSTEM VALUE" if _pg(para) and t in SEMPRE else ""
            para.executemany(f"INSERT INTO {t} ({', '.join(cols)}){sobre} VALUES ({', '.join('?' * len(cols))})", linhas)
    if _pg(para):  # o próximo número de cada tabela vem depois do maior copiado
        for t, c in IDENTIDADES.items():
            para.execute(f"SELECT setval(pg_get_serial_sequence('{t}', '{c}'), (SELECT coalesce(max({c}), 0) FROM {t}) + 1, false)")


def mover(backup, destino, email_ricardo):
    if not b._e_pg(destino):
        raise MudancaRecusada("o destino é um endereço postgresql://")
    de = _abrir(backup)
    para = b.conectar(destino)
    try:
        if para.execute("SELECT to_regclass('equipe')").fetchone()[0]:
            raise MudancaRecusada("este esquema do PostgreSQL já tem uma base: a mudança só vai para um esquema vazio")
        r = de.execute("SELECT id FROM equipe WHERE nome = 'Ricardo Suarez' AND papel = 'administrador' AND ativo = 1").fetchone()
        if r is None:
            raise MudancaRecusada("o backup não tem Ricardo Suarez como Administrador ativo")
        para.execute("BEGIN")
        try:
            b.criar_esquema(para, gatilhos=False)
            _copiar(de, para)
            para.execute("UPDATE equipe SET email = ? WHERE id = ?", (b._email_da_equipe(para, email_ricardo, r[0]), r[0]))
            para.execute("INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor",
                         (CHAVE_LOTE, json.dumps({"quem": r[0]})))
            b.criar_gatilhos(para)
            para.execute("COMMIT")
        except BaseException:
            para.execute("ROLLBACK")
            raise
    finally:
        para.close()
        de.close()


def _linhas_de(con, t, cols):
    linhas = [tuple(r[c] for c in cols) for r in con.execute(f"SELECT {', '.join(cols)} FROM {t}")]
    if t == "config":
        linhas = [x for x in linhas if x[cols.index("chave")] != CHAVE_LOTE]
    return sorted(linhas, key=lambda x: tuple((v is None, str(v)) for v in x))


def conferir(a, para):
    """As diferenças entre duas bases (SQLite ou PostgreSQL), tabela por tabela e linha por linha; vazio: iguais."""
    ca, cb = _abrir(a), _abrir(para)
    try:
        diferencas, tem_a, tem_b = [], _tabelas(ca), _tabelas(cb)
        for t in ORDEM:
            if t not in tem_a:
                continue
            if t not in tem_b:
                diferencas.append(f"{t}: falta no destino")
                continue
            cols = [c for c in _colunas(ca, t) if c in set(_colunas(cb, t)) and c not in IGNORAR.get(t, set())]
            la, lb = _linhas_de(ca, t, cols), _linhas_de(cb, t, cols)
            if len(la) != len(lb):
                diferencas.append(f"{t}: {len(la)} linhas na origem, {len(lb)} no destino")
            elif la != lb:
                primeira = next(i for i, (x, y) in enumerate(zip(la, lb)) if x != y)
                diferencas.append(f"{t}: a linha {primeira + 1} difere ({dict(zip(cols, la[primeira]))} → {dict(zip(cols, lb[primeira]))})")
        return diferencas
    finally:
        ca.close()
        cb.close()


def copiar_de_pg(origem, arquivo):
    """E5: o PostgreSQL inteiro num arquivo SQLite novo, no formato da V2.0 (as mesmas tabelas e gatilhos)."""
    arquivo = Path(arquivo)
    if arquivo.exists():
        raise MudancaRecusada(f"já existe: {arquivo}")
    de = _abrir(origem)
    para = sqlite3.connect(arquivo)
    para.row_factory = sqlite3.Row
    try:
        with b.leitura(de):  # a base num instante só; um arquivo que falhou no meio é apagado (abaixo)
            b.criar_esquema(para, gatilhos=False)
            _copiar(de, para)
            para.commit()
            b.criar_gatilhos(para)
    except BaseException:
        para.close()
        arquivo.unlink(missing_ok=True)
        raise
    finally:
        de.close()
    para.close()
    return arquivo


if __name__ == "__main__":
    acao, *resto = sys.argv[1:] or [""]
    if acao == "mover" and len(resto) == 3:
        mover(*resto)
        print("Mudança feita. Agora: python -I -B mudanca_pg.py conferir <backup> <destino>")
    elif acao == "conferir" and len(resto) == 2:
        d = conferir(*resto)
        print("\n".join(d) if d else "0 diferenças: as duas bases são iguais, linha por linha.")
        sys.exit(1 if d else 0)
    elif acao == "copiar" and len(resto) == 2:
        print(f"Cópia: {copiar_de_pg(*resto)}")
    else:
        print(__doc__)
        sys.exit(2)
