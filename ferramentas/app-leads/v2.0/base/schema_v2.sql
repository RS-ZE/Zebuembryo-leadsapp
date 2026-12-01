-- Base de Leads V2.0: esquema SQLite (25/11/2026).
-- As regras moram nas funções de gravação (base_v2.py), para irem junto quando o app for para a nuvem (2.1).
-- O banco repete as que custam pouco (chaves, únicos, CHECK), como última barreira.

PRAGMA foreign_keys = ON;

CREATE TABLE equipe (
    id    INTEGER PRIMARY KEY,
    nome  TEXT NOT NULL UNIQUE CHECK (length(trim(nome)) > 0),
    papel TEXT NOT NULL CHECK (papel IN ('administrador', 'vendedor', 'leitura')),
    ativo INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0, 1)),
    cargo TEXT NOT NULL DEFAULT '' CHECK (length(cargo) <= 80),  -- o cargo na empresa, não o acesso (maquete 19.1)
    -- 2.1 (maquete 19.5): o e-mail da empresa, minúsculo; é por ele que o app sabe quem entrou. NULL: ainda sem
    email TEXT UNIQUE CHECK (email IS NULL OR (email = lower(trim(email)) AND email LIKE '%_@_%._%')),
    ultimo_acesso TEXT  -- 2.1 (maquete 20.2): o dia do último acesso, AAAA-MM-DD; NULL = ainda não entrou
);

CREATE TABLE eventos (
    id   INTEGER PRIMARY KEY,
    nome TEXT NOT NULL UNIQUE CHECK (length(trim(nome)) > 0),
    tipo TEXT NOT NULL CHECK (tipo IN ('Feira', 'Tráfego pago', 'Lista de prospects', 'Outro')),
    ano  INTEGER NOT NULL CHECK (ano BETWEEN 2000 AND 2100),
    situacao  TEXT NOT NULL DEFAULT 'Ativo' CHECK (situacao IN ('Ativo', 'Encerrado')),
    arquivado INTEGER NOT NULL DEFAULT 0 CHECK (arquivado IN (0, 1)),   -- D2: somente leitura até restaurar
    -- Dados do evento (as configurações dele): vazio = não informado; o ano segue o início quando há início
    local  TEXT NOT NULL DEFAULT '',
    inicio TEXT NOT NULL DEFAULT '' CHECK (inicio = '' OR inicio GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    fim    TEXT NOT NULL DEFAULT '' CHECK (fim = '' OR fim GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    -- D6: só o tráfego pago tem dinheiro de anúncio; todo evento pode ter o valor dos negócios
    investimento REAL CHECK (investimento >= 0),
    impressoes   INTEGER CHECK (impressoes >= 0),
    cliques      INTEGER CHECK (cliques >= 0),
    receita      REAL CHECK (receita >= 0),
    CHECK (tipo = 'Tráfego pago' OR (investimento IS NULL AND impressoes IS NULL AND cliques IS NULL))
);

-- Q7: os campos próprios de cada evento; os valores ficam em leads.extras, pela chave
CREATE TABLE campos_evento (
    evento_id INTEGER NOT NULL REFERENCES eventos(id),
    chave     TEXT NOT NULL CHECK (length(chave) BETWEEN 1 AND 40 AND chave NOT GLOB '*[^a-z0-9_]*'),
    rotulo    TEXT NOT NULL CHECK (length(trim(rotulo)) > 0),
    tipo      TEXT NOT NULL CHECK (tipo IN ('Texto', 'Número', 'Data', 'Lista')),
    opcoes    TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(opcoes)),
    ordem     INTEGER NOT NULL,
    PRIMARY KEY (evento_id, chave)
);

CREATE TABLE evento_vendedores (
    evento_id   INTEGER NOT NULL REFERENCES eventos(id),
    vendedor_id INTEGER NOT NULL REFERENCES equipe(id),
    PRIMARY KEY (evento_id, vendedor_id)
);

-- As etapas de cada evento; evento_id NULL = as "Etapas padrão" (D14), que os leads pessoais também usam.
CREATE TABLE etapas (
    evento_id INTEGER REFERENCES eventos(id),
    id        TEXT NOT NULL CHECK (length(id) BETWEEN 1 AND 40 AND id NOT GLOB '*[^a-z0-9_]*'),
    nome      TEXT NOT NULL CHECK (length(trim(nome)) > 0),
    descricao TEXT NOT NULL DEFAULT '',
    cor       TEXT NOT NULL CHECK (cor GLOB '#[0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]'),
    grupo     TEXT NOT NULL CHECK (grupo IN ('base', 'andamento', 'oportunidade', 'encerrado')),
    ordem     INTEGER NOT NULL
);
CREATE UNIQUE INDEX ux_etapas ON etapas (coalesce(evento_id, 0), id);

-- A pessoa é quem tem o vendedor (D8): todos os leads dela têm esse vendedor.
CREATE TABLE pessoas (
    id          INTEGER PRIMARY KEY,
    vendedor_id INTEGER NOT NULL REFERENCES equipe(id)
);

-- Um telefone ou e-mail é de uma pessoa só: o banco não deixa o mesmo contato em duas pessoas.
CREATE TABLE contatos (
    pessoa_id INTEGER NOT NULL REFERENCES pessoas(id),
    tipo      TEXT NOT NULL CHECK (tipo IN ('telefone', 'email')),
    valor     TEXT NOT NULL CHECK (length(valor) > 0),
    PRIMARY KEY (tipo, valor)
);

CREATE TABLE leads (
    id        TEXT PRIMARY KEY,
    evento_id INTEGER REFERENCES eventos(id),           -- NULL = lead pessoal
    pessoa_id INTEGER REFERENCES pessoas(id),            -- NULL só quando o lead está "Para conferir" (D9)
    conferir_com TEXT REFERENCES leads(id),              -- o lead com que ele parece; NULL = não está para conferir
    -- os campos da base, os mesmos em todo evento (Q7); os campos próprios de um evento ficam em extras
    nome      TEXT NOT NULL DEFAULT '',
    telefone  TEXT NOT NULL DEFAULT '',
    ddi       TEXT NOT NULL DEFAULT '',
    pais      TEXT NOT NULL DEFAULT '',
    empresa   TEXT NOT NULL DEFAULT '',
    tipo      TEXT NOT NULL DEFAULT '',
    email     TEXT NOT NULL DEFAULT '',
    observacoes       TEXT NOT NULL DEFAULT '',
    proxima_acao      TEXT NOT NULL DEFAULT '',
    proxima_acao_data TEXT NOT NULL DEFAULT '',
    como_chegou       TEXT NOT NULL DEFAULT '',       -- leads pessoais
    aviso     TEXT NOT NULL DEFAULT '',               -- uma marca da importação, por exemplo "Telefone inválido"
    etapa     TEXT NOT NULL,
    descartado      INTEGER NOT NULL DEFAULT 0 CHECK (descartado IN (0, 1)),
    motivo_descarte TEXT NOT NULL DEFAULT '',
    entrada   TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M', 'now', '-3 hours')),  -- NULL = não se sabe (Expozebu, v1.5.1)
    entrada_por TEXT NOT NULL DEFAULT 'mao' CHECK (entrada_por IN ('mao', 'planilha', 'lote', 'troca')),  -- D16
    extras    TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(extras)),
    CHECK ((pessoa_id IS NULL) = (conferir_com IS NOT NULL))
);
-- D18: num evento, a pessoa é um lead só. Exceção da troca (D13): dois leads de hoje com o mesmo telefone no mesmo
-- evento ficam os dois, com um vendedor só.
CREATE UNIQUE INDEX ux_um_lead_por_pessoa_no_evento ON leads (evento_id, pessoa_id) WHERE entrada_por != 'troca';
CREATE UNIQUE INDEX ux_um_pessoal_por_pessoa ON leads (pessoa_id) WHERE evento_id IS NULL;

-- A pessoa de cada lead é procurada a cada gravação (o cadeado, D18): um índice simples
CREATE INDEX ix_leads_pessoa ON leads(pessoa_id);

-- O último número de lead dado: um id nunca volta, nem o de um lead apagado (o registro de alterações guarda os dois)
CREATE TABLE sequencias (
    nome   TEXT PRIMARY KEY,
    ultimo INTEGER NOT NULL
);

CREATE TABLE canais (
    nome  TEXT PRIMARY KEY CHECK (length(trim(nome)) > 0),
    ordem INTEGER NOT NULL
);

-- id: o do registro (man-… do app, wa-… e lig-… do lote diário), como hoje: repetir o mesmo registro não duplica
CREATE TABLE interacoes (
    id             TEXT PRIMARY KEY CHECK (length(id) BETWEEN 1 AND 100),
    lead_id        TEXT NOT NULL REFERENCES leads(id),
    data           TEXT NOT NULL CHECK (data GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]'),
    canal          TEXT NOT NULL REFERENCES canais(nome),
    direcao        TEXT NOT NULL CHECK (direcao IN ('enviada', 'recebida')),
    resumo         TEXT NOT NULL CHECK (length(trim(resumo)) > 0),
    etapa_nova     TEXT,                                 -- NULL = sem mudança de etapa
    registrado_por TEXT NOT NULL,                        -- fica na base e não aparece nas telas (v1.3)
    linha          TEXT,                                 -- como hoje: NULL = não gravado
    extras         TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(extras))
);
CREATE INDEX ix_interacoes_lead ON interacoes(lead_id, data);

-- Prazos e o carimbo da última atualização, como hoje (valor em JSON)
CREATE TABLE config (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL CHECK (json_valid(valor))
);

-- Quem está gravando agora (o mesmo mecanismo da base de hoje): cada gravação diz o autor dentro da transação.
CREATE TABLE contexto (
    id    INTEGER PRIMARY KEY CHECK (id = 1),
    autor TEXT
);
INSERT INTO contexto (id, autor) VALUES (1, NULL);

-- Registro de alterações (somente acréscimo): a linha inteira antes e depois, como JSON, e quem gravou.
-- Os gatilhos de cada tabela são gerados por base_v2.criar() a partir das colunas, para nenhuma ficar de fora.
CREATE TABLE alteracoes (
    n        INTEGER PRIMARY KEY AUTOINCREMENT,
    quando   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now', '-3 hours')),
    tabela   TEXT NOT NULL,
    registro TEXT NOT NULL,
    acao     TEXT NOT NULL CHECK (acao IN ('inserir', 'alterar', 'excluir')),
    antes    TEXT,
    depois   TEXT,
    autor    TEXT NOT NULL DEFAULT 'desconhecido'
);
-- O histórico de um lead lê o registro de alterações dele (o painel, a visão dos colegas): um índice
CREATE INDEX ix_alteracoes_registro ON alteracoes(tabela, registro);
CREATE TRIGGER alteracoes_sem_edicao BEFORE UPDATE ON alteracoes
BEGIN SELECT RAISE(ABORT, 'O registro de alterações não pode ser editado'); END;
CREATE TRIGGER alteracoes_sem_exclusao BEFORE DELETE ON alteracoes
BEGIN SELECT RAISE(ABORT, 'O registro de alterações não pode ser apagado'); END;
CREATE TRIGGER contexto_uma_linha BEFORE DELETE ON contexto
BEGIN SELECT RAISE(ABORT, 'A linha de contexto não pode ser apagada'); END;

-- A impressão de cada lista que entrou num evento (maquete 19.4): a mesma lista não cria outro evento (A) nem
-- entra duas vezes no mesmo (C). O conteúdo das linhas, nunca o nome do arquivo.
-- E7 e E8 (Release 2.1; Ricardo, 30/11/2026): cada correção, com quem, quando, o que era e o que ficou. Somente
-- acréscimo, como o registro de alterações. tipo: dados (Editar dados), contato (Corrigir), anular, desfazer (uma lista).
CREATE TABLE correcoes (
    n         INTEGER PRIMARY KEY AUTOINCREMENT,
    quando    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now', '-3 hours')),
    quem      TEXT NOT NULL,
    tipo      TEXT NOT NULL CHECK (tipo IN ('dados', 'contato', 'anular', 'desfazer')),
    lead_id   TEXT,
    registro  TEXT,
    evento_id INTEGER,
    antes     TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(antes)),
    depois    TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(depois)),
    motivo    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_correcoes_lead ON correcoes(lead_id);
CREATE TRIGGER correcoes_sem_edicao BEFORE UPDATE ON correcoes
BEGIN SELECT RAISE(ABORT, 'Uma correção não pode ser editada'); END;
CREATE TRIGGER correcoes_sem_exclusao BEFORE DELETE ON correcoes
BEGIN SELECT RAISE(ABORT, 'Uma correção não pode ser apagada'); END;

-- E8 (Release 2.1): cada lista que entrou num evento, com a faixa dela no registro de alterações (n_ini, n_fim], para
-- desfazê-la (maquete 22 v2). Sem chave para eventos: a lista que criou o evento pode levá-lo junto, e esta linha fica.
CREATE TABLE importacoes (
    id        INTEGER PRIMARY KEY,
    evento_id INTEGER NOT NULL,
    como      TEXT NOT NULL CHECK (como IN ('novo evento', 'importar')),
    quando    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now', '-3 hours')),
    quem      TEXT NOT NULL,
    n_ini     INTEGER NOT NULL,
    n_fim     INTEGER NOT NULL,
    impressao TEXT NOT NULL,
    desfeita  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_importacoes_evento ON importacoes(evento_id);

CREATE TABLE planilhas (
    impressao TEXT NOT NULL CHECK (length(impressao) = 64),
    evento_id INTEGER NOT NULL REFERENCES eventos(id),
    como      TEXT NOT NULL CHECK (como IN ('novo evento', 'importar')),
    quando    TEXT NOT NULL,
    PRIMARY KEY (impressao, evento_id)
);
