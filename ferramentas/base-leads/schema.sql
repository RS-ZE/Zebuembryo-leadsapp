-- Base de Leads Zebuembryo: esquema SQLite (04/11/2026)
-- Substitui o banco do app na versão na nuvem. Mesmos campos do app, com regras que o banco faz cumprir.
-- Toda alteração em leads, interacoes, etapas, canais e config fica registrada em "alteracoes", com a linha
-- inteira (antes e depois) e quem gravou (gatilhos no fim do arquivo; Auditoria 02, A2-m1).

PRAGMA foreign_keys = ON;

CREATE TABLE etapas (
    id        TEXT PRIMARY KEY,
    nome      TEXT NOT NULL,
    descricao TEXT NOT NULL DEFAULT '',
    cor       TEXT NOT NULL DEFAULT '',
    grupo     TEXT NOT NULL,
    ordem     INTEGER NOT NULL UNIQUE
);

CREATE TABLE canais (
    nome  TEXT PRIMARY KEY,
    ordem INTEGER NOT NULL UNIQUE
);

CREATE TABLE config (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);

CREATE TABLE leads (
    id                TEXT PRIMARY KEY CHECK (id GLOB '[LT][0-9][0-9][0-9]'),
    nome              TEXT NOT NULL DEFAULT '',
    telefone          TEXT NOT NULL DEFAULT '',
    ddi               TEXT NOT NULL DEFAULT '',
    pais              TEXT NOT NULL DEFAULT '',
    origem            TEXT NOT NULL,
    tipo              TEXT NOT NULL DEFAULT '',
    empresa           TEXT NOT NULL DEFAULT '',
    email             TEXT NOT NULL DEFAULT '',
    etapa             TEXT NOT NULL REFERENCES etapas(id),
    descartado        INTEGER NOT NULL DEFAULT 0 CHECK (descartado IN (0, 1)),
    motivo_descarte   TEXT NOT NULL DEFAULT '',
    data_entrada      TEXT,          -- NULL = o lead não tem este campo (leads da Expozebu)
    proxima_acao      TEXT NOT NULL DEFAULT '',
    proxima_acao_data TEXT NOT NULL DEFAULT '',
    observacoes       TEXT NOT NULL DEFAULT '',
    num_original      INTEGER,
    ref_origem        TEXT,          -- NULL = idem
    -- campos que o app tinha e esta tabela ainda não conhece (nada se perde na importação)
    extras            TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(extras))
);

CREATE TABLE interacoes (
    id             TEXT PRIMARY KEY,
    lead_id        TEXT NOT NULL REFERENCES leads(id) ON DELETE RESTRICT,
    data           TEXT NOT NULL CHECK (data GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]'),
    canal          TEXT NOT NULL REFERENCES canais(nome),
    direcao        TEXT NOT NULL CHECK (direcao IN ('enviada', 'recebida')),
    resumo         TEXT NOT NULL CHECK (length(trim(resumo)) > 0),
    etapa_nova     TEXT REFERENCES etapas(id),   -- NULL = sem mudança de etapa
    registrado_por TEXT NOT NULL,
    linha          TEXT,          -- NULL = o app não gravou este campo (registros manuais do app da versão na nuvem)
    extras         TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(extras))
);

CREATE INDEX ix_interacoes_lead ON interacoes(lead_id, data);
CREATE INDEX ix_leads_telefone ON leads(telefone);

-- Registro de alterações: quem mudou o quê e quando (somente acréscimo)
-- antes/depois guardam a linha INTEIRA (todas as colunas), como JSON. autor diz quem gravou (ver "contexto").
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

-- Quem está gravando agora. Cada gravação das ferramentas diz o autor dentro da própria transação
-- (base_leads.escrita: "app (Ricardo)", "Amy (lote <impressão digital>)", "importação (...)") e o apaga antes
-- de terminar. Uma gravação que não disser quem é (um visualizador de banco, por exemplo) fica "desconhecido".
CREATE TABLE contexto (
    id    INTEGER PRIMARY KEY CHECK (id = 1),
    autor TEXT
);
INSERT INTO contexto (id, autor) VALUES (1, NULL);

CREATE TRIGGER alteracoes_sem_edicao BEFORE UPDATE ON alteracoes
BEGIN SELECT RAISE(ABORT, 'O registro de alterações não pode ser editado'); END;
CREATE TRIGGER alteracoes_sem_exclusao BEFORE DELETE ON alteracoes
BEGIN SELECT RAISE(ABORT, 'O registro de alterações não pode ser apagado'); END;
CREATE TRIGGER contexto_uma_linha BEFORE DELETE ON contexto
BEGIN SELECT RAISE(ABORT, 'A linha de contexto não pode ser apagada'); END;

-- leads: a linha inteira
CREATE TRIGGER leads_ins AFTER INSERT ON leads BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, depois, autor)
    VALUES ('leads', NEW.id, 'inserir', json_object(
        'id', NEW.id, 'nome', NEW.nome, 'telefone', NEW.telefone, 'ddi', NEW.ddi, 'pais', NEW.pais,
        'origem', NEW.origem, 'tipo', NEW.tipo, 'empresa', NEW.empresa, 'email', NEW.email, 'etapa', NEW.etapa,
        'descartado', NEW.descartado, 'motivo_descarte', NEW.motivo_descarte, 'data_entrada', NEW.data_entrada,
        'proxima_acao', NEW.proxima_acao, 'proxima_acao_data', NEW.proxima_acao_data, 'observacoes', NEW.observacoes,
        'num_original', NEW.num_original, 'ref_origem', NEW.ref_origem, 'extras', json(NEW.extras)),
        coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;
CREATE TRIGGER leads_upd AFTER UPDATE ON leads BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, antes, depois, autor)
    VALUES ('leads', NEW.id, 'alterar',
        json_object(
            'id', OLD.id, 'nome', OLD.nome, 'telefone', OLD.telefone, 'ddi', OLD.ddi, 'pais', OLD.pais,
            'origem', OLD.origem, 'tipo', OLD.tipo, 'empresa', OLD.empresa, 'email', OLD.email, 'etapa', OLD.etapa,
            'descartado', OLD.descartado, 'motivo_descarte', OLD.motivo_descarte, 'data_entrada', OLD.data_entrada,
            'proxima_acao', OLD.proxima_acao, 'proxima_acao_data', OLD.proxima_acao_data, 'observacoes', OLD.observacoes,
            'num_original', OLD.num_original, 'ref_origem', OLD.ref_origem, 'extras', json(OLD.extras)),
        json_object(
            'id', NEW.id, 'nome', NEW.nome, 'telefone', NEW.telefone, 'ddi', NEW.ddi, 'pais', NEW.pais,
            'origem', NEW.origem, 'tipo', NEW.tipo, 'empresa', NEW.empresa, 'email', NEW.email, 'etapa', NEW.etapa,
            'descartado', NEW.descartado, 'motivo_descarte', NEW.motivo_descarte, 'data_entrada', NEW.data_entrada,
            'proxima_acao', NEW.proxima_acao, 'proxima_acao_data', NEW.proxima_acao_data, 'observacoes', NEW.observacoes,
            'num_original', NEW.num_original, 'ref_origem', NEW.ref_origem, 'extras', json(NEW.extras)),
        coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;
CREATE TRIGGER leads_del AFTER DELETE ON leads BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, antes, autor)
    VALUES ('leads', OLD.id, 'excluir', json_object(
        'id', OLD.id, 'nome', OLD.nome, 'telefone', OLD.telefone, 'ddi', OLD.ddi, 'pais', OLD.pais,
        'origem', OLD.origem, 'tipo', OLD.tipo, 'empresa', OLD.empresa, 'email', OLD.email, 'etapa', OLD.etapa,
        'descartado', OLD.descartado, 'motivo_descarte', OLD.motivo_descarte, 'data_entrada', OLD.data_entrada,
        'proxima_acao', OLD.proxima_acao, 'proxima_acao_data', OLD.proxima_acao_data, 'observacoes', OLD.observacoes,
        'num_original', OLD.num_original, 'ref_origem', OLD.ref_origem, 'extras', json(OLD.extras)),
        coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;

-- interacoes: a linha inteira (numa troca de identificador, "antes" guarda o id antigo e "registro" o novo)
CREATE TRIGGER interacoes_ins AFTER INSERT ON interacoes BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, depois, autor)
    VALUES ('interacoes', NEW.id, 'inserir', json_object(
        'id', NEW.id, 'lead_id', NEW.lead_id, 'data', NEW.data, 'canal', NEW.canal, 'direcao', NEW.direcao,
        'resumo', NEW.resumo, 'etapa_nova', NEW.etapa_nova, 'registrado_por', NEW.registrado_por,
        'linha', NEW.linha, 'extras', json(NEW.extras)),
        coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;
CREATE TRIGGER interacoes_upd AFTER UPDATE ON interacoes BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, antes, depois, autor)
    VALUES ('interacoes', NEW.id, 'alterar',
        json_object(
            'id', OLD.id, 'lead_id', OLD.lead_id, 'data', OLD.data, 'canal', OLD.canal, 'direcao', OLD.direcao,
            'resumo', OLD.resumo, 'etapa_nova', OLD.etapa_nova, 'registrado_por', OLD.registrado_por,
            'linha', OLD.linha, 'extras', json(OLD.extras)),
        json_object(
            'id', NEW.id, 'lead_id', NEW.lead_id, 'data', NEW.data, 'canal', NEW.canal, 'direcao', NEW.direcao,
            'resumo', NEW.resumo, 'etapa_nova', NEW.etapa_nova, 'registrado_por', NEW.registrado_por,
            'linha', NEW.linha, 'extras', json(NEW.extras)),
        coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;
CREATE TRIGGER interacoes_del AFTER DELETE ON interacoes BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, antes, autor)
    VALUES ('interacoes', OLD.id, 'excluir', json_object(
        'id', OLD.id, 'lead_id', OLD.lead_id, 'data', OLD.data, 'canal', OLD.canal, 'direcao', OLD.direcao,
        'resumo', OLD.resumo, 'etapa_nova', OLD.etapa_nova, 'registrado_por', OLD.registrado_por,
        'linha', OLD.linha, 'extras', json(OLD.extras)),
        coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;

-- Configurações: etapas, canais e os valores de config (prazos e o carimbo do lote diário)
CREATE TRIGGER etapas_ins AFTER INSERT ON etapas BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, depois, autor)
    VALUES ('etapas', NEW.id, 'inserir', json_object('id', NEW.id, 'nome', NEW.nome, 'descricao', NEW.descricao,
        'cor', NEW.cor, 'grupo', NEW.grupo, 'ordem', NEW.ordem), coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;
CREATE TRIGGER etapas_upd AFTER UPDATE ON etapas BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, antes, depois, autor)
    VALUES ('etapas', NEW.id, 'alterar',
        json_object('id', OLD.id, 'nome', OLD.nome, 'descricao', OLD.descricao, 'cor', OLD.cor, 'grupo', OLD.grupo, 'ordem', OLD.ordem),
        json_object('id', NEW.id, 'nome', NEW.nome, 'descricao', NEW.descricao, 'cor', NEW.cor, 'grupo', NEW.grupo, 'ordem', NEW.ordem),
        coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;
CREATE TRIGGER etapas_del AFTER DELETE ON etapas BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, antes, autor)
    VALUES ('etapas', OLD.id, 'excluir', json_object('id', OLD.id, 'nome', OLD.nome, 'descricao', OLD.descricao,
        'cor', OLD.cor, 'grupo', OLD.grupo, 'ordem', OLD.ordem), coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;
CREATE TRIGGER canais_ins AFTER INSERT ON canais BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, depois, autor)
    VALUES ('canais', NEW.nome, 'inserir', json_object('nome', NEW.nome, 'ordem', NEW.ordem),
        coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;
CREATE TRIGGER canais_upd AFTER UPDATE ON canais BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, antes, depois, autor)
    VALUES ('canais', NEW.nome, 'alterar', json_object('nome', OLD.nome, 'ordem', OLD.ordem), json_object('nome', NEW.nome, 'ordem', NEW.ordem),
        coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;
CREATE TRIGGER canais_del AFTER DELETE ON canais BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, antes, autor)
    VALUES ('canais', OLD.nome, 'excluir', json_object('nome', OLD.nome, 'ordem', OLD.ordem),
        coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;
CREATE TRIGGER config_ins AFTER INSERT ON config BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, depois, autor)
    VALUES ('config', NEW.chave, 'inserir', json_object('chave', NEW.chave, 'valor', json(NEW.valor)),
        coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;
CREATE TRIGGER config_upd AFTER UPDATE ON config BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, antes, depois, autor)
    VALUES ('config', NEW.chave, 'alterar', json_object('chave', OLD.chave, 'valor', json(OLD.valor)),
        json_object('chave', NEW.chave, 'valor', json(NEW.valor)), coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;
CREATE TRIGGER config_del AFTER DELETE ON config BEGIN
    INSERT INTO alteracoes (tabela, registro, acao, antes, autor)
    VALUES ('config', OLD.chave, 'excluir', json_object('chave', OLD.chave, 'valor', json(OLD.valor)),
        coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido'));
END;
