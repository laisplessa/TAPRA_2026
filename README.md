# TAPRA_2026 – Pipeline de dados ITSM

### Alunos: Laís Philippi Lessa, Maria Fernanda de Jesus e Tiago Machado Fermiano.
### Turma: 144 6AN

<img width="1329" height="110" alt="image" src="https://github.com/user-attachments/assets/87377682-c5a3-4508-8994-dcf189741d90" />

<img width="1514" height="730" alt="Sem título-2026-09-30-1933" src="https://github.com/user-attachments/assets/757a3f84-3dbc-48b3-9b1f-0c03c21570aa" />

## Visão geral

O projeto lê os dados de chamados de TI (ITSM) de um banco SQL Server de origem e os disponibiliza para análise:

```
Banco de origem (itsm)
   │
   ├──► Azure Function extract_*  ──►  Data Lake, container "bronze" (JSON particionado por data)
   │
   └──► Azure Function load_banco_destino  ──►  Banco de destino (itsm, com PKs e FKs)
                                                     │
                                                     └──►  Dashboard (Streamlit)
```

| Parte | Arquivo | O que faz |
|---|---|---|
| Extração para o bronze | `function_app.py` (`extract_*`) | Uma função por tabela. Lê `SELECT *` da origem e grava um JSON em `bronze/itsm/<tabela>/ano=/mes=/dia=/`. Roda todo dia às 02:00 (Brasília). |
| Carga do banco de destino | `function_app.py` (`load_banco_destino`) | Copia as 10 tabelas para o banco de destino em uma única transação, respeitando as chaves estrangeiras. Roda todo dia às 03:00 (Brasília). |
| Estrutura do destino | `DDL_DESTINO.sql` | Cria as tabelas do destino com chaves primárias, estrangeiras e regras de valores. |
| Dashboard | `dashboard/app.py` | Mostra os indicadores lendo o banco de destino ao vivo. |
| CI/CD | `.github/workflows/ci.yml` | A cada push na `main`: valida o código (isort, Black, Ruff, py_compile) e, se passar, publica a Function na Azure. |

## Carga do banco de destino

1. Apaga os dados das tabelas filhas para as pais (assim nenhuma FK é violada).
2. Insere das tabelas pais para as filhas: `categoria`, `cliente_organizacao`, `fila`, `sla`, `analista`, `solicitante`, `chamado`, `chamado_sla`, `chamado_status_historico`, `csat_avaliacao`.
3. Usa `IDENTITY_INSERT` para manter os mesmos IDs da origem, preservando os relacionamentos.
4. Se qualquer etapa falhar, faz rollback e o destino continua com os dados do dia anterior.

## Indicadores do dashboard

1. Total de chamados
2. Chamados abertos por mês
3. Chamados por status
4. Chamados por prioridade
5. Chamados x Analista
6. % de chamados dentro do SLA

Cada indicador tem a sua consulta SQL no topo de `dashboard/app.py`.

### Como rodar o dashboard

```powershell
cd dashboard
pip install -r requirements.txt
copy .streamlit\secrets.toml.example .streamlit\secrets.toml   # e preencha usuário e senha
py -m streamlit run app.py
```

É necessário o **ODBC Driver 18 for SQL Server** e o IP da máquina liberado no firewall do SQL Server.

## Segredos

Nenhuma senha fica no código nem no repositório:

- **Function App:** as credenciais dos bancos ficam nas variáveis de ambiente da Function (`HOST`, `DATABASE`, `USER`, `PASSWORD` para a origem; `HOST_DESTINO`, `DB_DESTINO`, `USER_DESTINO`, `PASSWORD_DESTINO` para o destino) e o acesso ao Data Lake em `DATALAKE_CONNECTION_STRING`. O código só lê com `os.getenv` e o log mostra apenas servidor e banco, nunca usuário ou senha.
- **GitHub Actions:** o login na Azure usa OIDC, com `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` e `AZURE_SUBSCRIPTION_ID` guardados em *Secrets* do repositório.
- **Dashboard:** as credenciais ficam em `dashboard/.streamlit/secrets.toml`, que está no `.gitignore`.
