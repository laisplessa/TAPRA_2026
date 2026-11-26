"""Dashboard de indicadores do projeto ITSM.

Le os dados direto do banco de destino (db-tapra-144-6an-lais), que e
populado uma vez por dia pela Azure Function `load_banco_destino`.

Como rodar (dentro da pasta dashboard):
    py -m streamlit run app.py
"""

import pandas as pd
import plotly.express as px
import pyodbc
import streamlit as st

# ---------------------------------------------------------------------------
# Consultas SQL de cada indicador
# ---------------------------------------------------------------------------

# 1. Total de chamados
SQL_TOTAL = "SELECT COUNT(*) AS total FROM itsm.chamado"

# 2. Chamados abertos por mes (pela data de criacao)
SQL_POR_MES = """
SELECT FORMAT(dt_criacao, 'yyyy-MM') AS mes, COUNT(*) AS chamados
FROM itsm.chamado
GROUP BY FORMAT(dt_criacao, 'yyyy-MM')
ORDER BY mes
"""

# 3. Chamados por status
SQL_POR_STATUS = """
SELECT ds_status_chamado AS status, COUNT(*) AS chamados
FROM itsm.chamado
GROUP BY ds_status_chamado
"""

# 4. Chamados por prioridade
SQL_POR_PRIORIDADE = """
SELECT ds_prioridade AS prioridade, COUNT(*) AS chamados
FROM itsm.chamado
GROUP BY ds_prioridade
"""

# 5. Chamados x Analista (analista atual responsavel pelo chamado)
SQL_POR_ANALISTA = """
SELECT a.nm_analista AS analista, a.ds_nivel AS nivel, COUNT(*) AS chamados
FROM itsm.chamado c
JOIN itsm.analista a ON a.id_analista = c.id_analista_atual
GROUP BY a.nm_analista, a.ds_nivel
ORDER BY chamados DESC
"""

# 6. % de chamados dentro do SLA
# Um chamado esta fora do SLA se tiver algum registro com fl_breach = 1.
SQL_SLA = """
SELECT COUNT(*) AS total,
       SUM(CASE WHEN violado = 0 THEN 1 ELSE 0 END) AS dentro_sla
FROM (
    SELECT id_chamado, MAX(CAST(fl_breach AS int)) AS violado
    FROM itsm.chamado_sla
    GROUP BY id_chamado
) AS sla_por_chamado
"""

# ---------------------------------------------------------------------------
# Traducoes e cores
# ---------------------------------------------------------------------------

STATUS_PT = {
    "OPEN": "Aberto",
    "IN_PROGRESS": "Em andamento",
    "PENDING": "Pendente",
    "RESOLVED": "Resolvido",
    "CLOSED": "Fechado",
    "CANCELLED": "Cancelado",
}
STATUS_EM_ABERTO = ["Aberto", "Em andamento", "Pendente"]

PRIORIDADE_PT = {
    "LOW": "Baixa",
    "MEDIUM": "Média",
    "HIGH": "Alta",
    "CRITICAL": "Crítica",
}
ORDEM_PRIORIDADE = ["Baixa", "Média", "Alta", "Crítica"]

COR_PRINCIPAL = "#2563eb"
CORES_PRIORIDADE = {
    "Baixa": "#22c55e",
    "Média": "#eab308",
    "Alta": "#f97316",
    "Crítica": "#ef4444",
}
CORES_NIVEL = {"N1": "#93c5fd", "N2": "#3b82f6", "N3": "#1e40af"}
CORES_SLA = {"Dentro do SLA": "#22c55e", "Fora do SLA": "#ef4444"}


# ---------------------------------------------------------------------------
# Acesso ao banco
# ---------------------------------------------------------------------------


def get_connection() -> pyodbc.Connection:
    """Abre a conexao com o banco de destino.

    As credenciais ficam em .streamlit/secrets.toml (fora do git).
    """
    db = st.secrets["banco_destino"]
    driver = db.get("driver", "ODBC Driver 18 for SQL Server")
    conn_str = (
        f"DRIVER={{{driver}}};"
        f"SERVER={db['host']};"
        f"DATABASE={db['database']};"
        f"UID={db['user']};"
        f"PWD={db['password']};"
        "Encrypt=yes;TrustServerCertificate=no;Connection Timeout=30;"
    )
    return pyodbc.connect(conn_str)


@st.cache_data(ttl=600)
def consultar(sql: str) -> pd.DataFrame:
    """Executa a consulta e devolve um DataFrame (guardado em cache por 10 min)."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(sql)
        colunas = [coluna[0] for coluna in cursor.description]
        linhas = [tuple(linha) for linha in cursor.fetchall()]
    finally:
        conn.close()
    return pd.DataFrame(linhas, columns=colunas)


def carregar_dados() -> dict[str, pd.DataFrame]:
    """Busca os dados de todos os indicadores e traduz os valores."""
    por_status = consultar(SQL_POR_STATUS)
    por_status["status"] = por_status["status"].map(STATUS_PT)

    por_prioridade = consultar(SQL_POR_PRIORIDADE)
    por_prioridade["prioridade"] = por_prioridade["prioridade"].map(PRIORIDADE_PT)

    por_mes = consultar(SQL_POR_MES)
    por_mes["mes"] = pd.to_datetime(por_mes["mes"])

    return {
        "total": consultar(SQL_TOTAL),
        "por_mes": por_mes,
        "por_status": por_status,
        "por_prioridade": por_prioridade,
        "por_analista": consultar(SQL_POR_ANALISTA),
        "sla": consultar(SQL_SLA),
    }


# ---------------------------------------------------------------------------
# Tela
# ---------------------------------------------------------------------------


def ajustar_layout(fig):
    """Aplica o mesmo estilo em todos os graficos."""
    fig.update_layout(
        margin={"l": 10, "r": 10, "t": 10, "b": 10},
        height=320,
        legend_title_text="",
    )
    return fig


def main() -> None:
    st.set_page_config(page_title="Dashboard ITSM", page_icon="📊", layout="wide")

    st.title("📊 Dashboard de Chamados – ITSM")
    st.caption(
        "Dados do banco de destino, atualizados diariamente pela Azure Function "
        "`load_banco_destino`."
    )

    try:
        dados = carregar_dados()
    except (pyodbc.Error, KeyError, FileNotFoundError) as exc:
        st.error(
            "Não foi possível conectar no banco de destino. Confira o arquivo "
            "`.streamlit/secrets.toml` e se o seu IP está liberado no firewall "
            f"do SQL Server.\n\nDetalhe: {exc}"
        )
        st.stop()

    total = int(dados["total"]["total"].iloc[0])
    sla = dados["sla"].iloc[0]
    sla_total = int(sla["total"] or 0)
    dentro_sla = int(sla["dentro_sla"] or 0)
    pct_sla = dentro_sla / sla_total * 100 if sla_total else 0
    por_status = dados["por_status"]
    em_aberto = int(
        por_status.loc[por_status["status"].isin(STATUS_EM_ABERTO), "chamados"].sum()
    )

    # --- Cartoes com os numeros principais ---------------------------------
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total de chamados", f"{total}")
    c2.metric("Chamados em aberto", f"{em_aberto}")
    c3.metric("Dentro do SLA", f"{pct_sla:.1f}%".replace(".", ","))
    c4.metric("Fora do SLA", f"{sla_total - dentro_sla}")

    st.divider()

    # --- Chamados abertos por mes ------------------------------------------
    st.subheader("Chamados abertos por mês")
    fig_mes = px.bar(
        dados["por_mes"],
        x="mes",
        y="chamados",
        text="chamados",
        labels={"mes": "Mês", "chamados": "Chamados"},
        color_discrete_sequence=[COR_PRINCIPAL],
    )
    fig_mes.update_xaxes(dtick="M1", tickformat="%m/%Y")
    st.plotly_chart(ajustar_layout(fig_mes))

    # --- Status, prioridade e SLA ------------------------------------------
    col_status, col_prioridade, col_sla = st.columns(3)

    with col_status:
        st.subheader("Por status")
        fig_status = px.pie(
            por_status,
            names="status",
            values="chamados",
            hole=0.5,
            color_discrete_sequence=px.colors.qualitative.Set2,
        )
        st.plotly_chart(ajustar_layout(fig_status))

    with col_prioridade:
        st.subheader("Por prioridade")
        fig_prioridade = px.bar(
            dados["por_prioridade"],
            x="prioridade",
            y="chamados",
            text="chamados",
            color="prioridade",
            color_discrete_map=CORES_PRIORIDADE,
            category_orders={"prioridade": ORDEM_PRIORIDADE},
            labels={"prioridade": "Prioridade", "chamados": "Chamados"},
        )
        fig_prioridade.update_layout(showlegend=False)
        st.plotly_chart(ajustar_layout(fig_prioridade))

    with col_sla:
        st.subheader("SLA")
        sla_df = pd.DataFrame(
            {
                "situacao": ["Dentro do SLA", "Fora do SLA"],
                "chamados": [dentro_sla, sla_total - dentro_sla],
            }
        )
        fig_sla = px.pie(
            sla_df,
            names="situacao",
            values="chamados",
            hole=0.5,
            color="situacao",
            color_discrete_map=CORES_SLA,
        )
        st.plotly_chart(ajustar_layout(fig_sla))

    # --- Chamados x Analista -----------------------------------------------
    st.subheader("Chamados x Analista")
    por_analista = dados["por_analista"].sort_values("chamados")
    fig_analista = px.bar(
        por_analista,
        x="chamados",
        y="analista",
        orientation="h",
        text="chamados",
        color="nivel",
        color_discrete_map=CORES_NIVEL,
        category_orders={"nivel": ["N1", "N2", "N3"]},
        labels={"analista": "", "chamados": "Chamados", "nivel": "Nível"},
    )
    fig_analista.update_layout(yaxis={"categoryorder": "total ascending"})
    fig_analista = ajustar_layout(fig_analista)
    fig_analista.update_layout(height=max(320, 28 * len(por_analista)))
    st.plotly_chart(fig_analista)


main()
