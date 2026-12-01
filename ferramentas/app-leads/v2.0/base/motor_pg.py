"""A conexão PostgreSQL da base V2 (Release 2.1, fatia 11.1; 30/11/2026).

base_v2.py escreve o SQL uma vez, com `?`, e fala com a conexão do jeito do sqlite3 (execute, executemany,
executescript, linhas por nome e por posição). Esta classe dá esse mesmo jeito sobre o psycopg 3, para as regras
morarem num lugar só. Ela só traduz a forma (os `?`, o BEGIN); o que muda de sentido entre os dois bancos fica
escrito em base_v2.py, perto da regra.
"""
import psycopg
from psycopg import errors  # noqa: F401  (base_v2 usa psycopg.IntegrityError)

IntegrityError = psycopg.IntegrityError


def _marcadores(sql):
    """`?` -> `%s` fora das aspas; `%` -> `%%` (o psycopg lê `%` como marcador quando há parâmetros)."""
    saida, aspas = [], False
    for c in sql:
        if c == "'":
            aspas = not aspas
        if c == "%":
            saida.append("%%")
        elif c == "?" and not aspas:
            saida.append("%s")
        else:
            saida.append(c)
    return "".join(saida)


class Linha:
    """Uma linha como a sqlite3.Row: por nome, por posição, keys() e dict(linha)."""
    __slots__ = ("_v", "_n")

    def __init__(self, valores, nomes):
        self._v, self._n = valores, nomes

    def __getitem__(self, k):
        return self._v[self._n[k]] if isinstance(k, str) else self._v[k]

    def __iter__(self):
        return iter(self._v)

    def __len__(self):
        return len(self._v)

    def keys(self):
        return list(self._n)

    def __eq__(self, outra):
        return tuple(self) == tuple(outra)

    def __repr__(self):
        return f"Linha({dict(zip(self._n, self._v))})"


def _fabrica(cursor):
    nomes = {d.name: i for i, d in enumerate(cursor.description or ())}
    return lambda valores: Linha(valores, nomes)


class _Cursor:
    def __init__(self, cur):
        self._c = cur

    def fetchone(self):
        return self._c.fetchone() if self._c.description else None

    def fetchall(self):
        return self._c.fetchall() if self._c.description else []

    def __iter__(self):
        return iter(self.fetchall())

    @property
    def rowcount(self):
        return self._c.rowcount


class Conexao:
    """O jeito do sqlite3 sobre o psycopg. autocommit: as transações são os BEGIN e COMMIT de base_v2."""
    motor = "pg"

    def __init__(self, uri):
        self._con = psycopg.connect(uri, autocommit=True, row_factory=_fabrica)
        self.isolation_level = None  # base_v2 o põe; aqui não muda nada

    def execute(self, sql, parametros=None):
        cabeca = sql.strip().upper()
        if cabeca == "BEGIN IMMEDIATE":  # quem grava: o UPDATE de contexto, logo depois, é a vez de escrever
            sql = "BEGIN"
        elif cabeca == "BEGIN":  # quem só lê: a base num instante só
            sql = "BEGIN ISOLATION LEVEL REPEATABLE READ"
        if parametros is None:
            return _Cursor(self._con.execute(sql))
        return _Cursor(self._con.execute(_marcadores(sql), tuple(parametros)))

    def executemany(self, sql, sequencia):
        cur = self._con.cursor()
        cur.executemany(_marcadores(sql), [tuple(p) for p in sequencia])
        return _Cursor(cur)

    def executescript(self, script):
        self._con.execute(script)

    def close(self):
        self._con.close()
