# Acompanhamento de Leads Comercial (Zebuembryo)

Código do app de leads, Release 2.1 (a versão online). Só código: nenhum dado, senha ou token.

- `ferramentas/app-leads/v2.0/app/`: a página (`pagina-v2.html` + `regras.js`, montadas por `montar_app.py`) e a página
  depois de "Sair".
- `ferramentas/app-leads/v2.0/api/`: a API no Azure Static Web Apps (funções gerenciadas, Python 3.11), a configuração do
  site e `empacotar.py`, que monta a pasta publicada.
- `ferramentas/app-leads/v2.0/base/`: as regras e a base (SQLite e PostgreSQL).
- `ferramentas/app-leads/v2.0/servidor/`, `lote/`, `troca/`: o servidor local, o lote diário e a mudança para o
  PostgreSQL.
- `ferramentas/app-leads/v2.0/bancada/`: os testes. Cada um roda sozinho: `python -I -B testar_base.py` (mais `--pg`
  com o PostgreSQL de testes), `testar_api.py`, `testar_mudanca.py`, `testar_servidor.py`, `testar_lote_v2.py`,
  `node testar_regras.mjs`.
- `ferramentas/base-leads/`: a versão anterior, de que a 2.1 ainda usa partes.

`montar_app.py` tira os logos da página da versão anterior (`ferramentas/app-leads/acompanhamento-leads.html`, conferida
pelo SHA-256), guardada fora deste repositório; a página montada (`app-leads-v2.html`) já vem aqui.

A publicação continua pelo PowerShell do administrador: `empacotar.py` monta a pasta e o `swa deploy` a envia, com o
token do site digitado num campo escondido.
