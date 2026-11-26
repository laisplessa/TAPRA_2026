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

# 6b. SLA aberto por prioridade (mesma regra do indicador 6)
SQL_SLA_POR_PRIORIDADE = """
SELECT c.ds_prioridade AS prioridade,
       SUM(CASE WHEN s.violado = 0 THEN 1 ELSE 0 END) AS dentro,
       SUM(s.violado) AS fora
FROM (
    SELECT id_chamado, MAX(CAST(fl_breach AS int)) AS violado
    FROM itsm.chamado_sla
    GROUP BY id_chamado
) AS s
JOIN itsm.chamado c ON c.id_chamado = s.id_chamado
GROUP BY c.ds_prioridade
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
CORES_STATUS = {
    "Aberto": "#3b82f6",
    "Em andamento": "#8b5cf6",
    "Pendente": "#f59e0b",
    "Resolvido": "#22c55e",
    "Fechado": "#64748b",
    "Cancelado": "#cbd5e1",
}

PRIORIDADE_PT = {
    "LOW": "Baixa",
    "MEDIUM": "Média",
    "HIGH": "Alta",
    "CRITICAL": "Crítica",
}
ORDEM_PRIORIDADE = ["Baixa", "Média", "Alta", "Crítica"]
CORES_PRIORIDADE = {
    "Baixa": "#22c55e",
    "Média": "#eab308",
    "Alta": "#f97316",
    "Crítica": "#ef4444",
}

MESES_PT = ["jan", "fev", "mar", "abr", "mai", "jun"]
MESES_PT += ["jul", "ago", "set", "out", "nov", "dez"]

COR_PRINCIPAL = "#2563eb"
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

    sla_prioridade = consultar(SQL_SLA_POR_PRIORIDADE)
    sla_prioridade["prioridade"] = sla_prioridade["prioridade"].map(PRIORIDADE_PT)

    # "2026-04" -> "abr/26", mantendo a ordem cronologica da consulta
    por_mes = consultar(SQL_POR_MES)
    datas = pd.to_datetime(por_mes["mes"])
    por_mes["rotulo"] = [f"{MESES_PT[d.month - 1]}/{d:%y}" for d in datas]

    return {
        "total": consultar(SQL_TOTAL),
        "por_mes": por_mes,
        "por_status": por_status,
        "por_prioridade": por_prioridade,
        "por_analista": consultar(SQL_POR_ANALISTA),
        "sla": consultar(SQL_SLA),
        "sla_prioridade": sla_prioridade,
    }


# ---------------------------------------------------------------------------
# Graficos
# ---------------------------------------------------------------------------


def ajustar_layout(fig, altura: int = 340):
    """Aplica o mesmo estilo em todos os graficos."""
    fig.update_layout(
        margin={"l": 10, "r": 10, "t": 30, "b": 10},
        height=altura,
        legend_title_text="",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def grafico_por_mes(por_mes: pd.DataFrame):
    media = por_mes["chamados"].mean()
    fig = px.bar(
        por_mes,
        x="rotulo",
        y="chamados",
        text="chamados",
        labels={"rotulo": "Mês", "chamados": "Chamados"},
        color_discrete_sequence=[COR_PRINCIPAL],
    )
    fig.add_hline(
        y=media,
        line_dash="dot",
        line_color="#64748b",
        annotation_text=f"média: {media:.0f}",
        annotation_position="top left",
    )
    return ajustar_layout(fig, 380)


def grafico_status(por_status: pd.DataFrame):
    fig = px.pie(
        por_status,
        names="status",
        values="chamados",
        hole=0.55,
        color="status",
        color_discrete_map=CORES_STATUS,
    )
    fig.update_traces(textinfo="value+percent")
    return ajustar_layout(fig, 380)


def grafico_prioridade(por_prioridade: pd.DataFrame):
    fig = px.bar(
        por_prioridade,
        x="prioridade",
        y="chamados",
        text="chamados",
        color="prioridade",
        color_discrete_map=CORES_PRIORIDADE,
        category_orders={"prioridade": ORDEM_PRIORIDADE},
        labels={"prioridade": "Prioridade", "chamados": "Chamados"},
    )
    fig.update_layout(showlegend=False)
    return ajustar_layout(fig)


def grafico_sla(dentro: int, fora: int):
    sla_df = pd.DataFrame(
        {"situacao": ["Dentro do SLA", "Fora do SLA"], "chamados": [dentro, fora]}
    )
    fig = px.pie(
        sla_df,
        names="situacao",
        values="chamados",
        hole=0.55,
        color="situacao",
        color_discrete_map=CORES_SLA,
    )
    fig.update_traces(textinfo="value+percent")
    return ajustar_layout(fig)


def grafico_sla_por_prioridade(sla_prioridade: pd.DataFrame):
    """Barras empilhadas em 100%: quanto de cada prioridade cumpriu o SLA."""
    df = sla_prioridade.copy()
    total = df["dentro"] + df["fora"]
    df["Dentro do SLA"] = (df["dentro"] / total * 100).round(1)
    df["Fora do SLA"] = (df["fora"] / total * 100).round(1)
    longo = df.melt(
        id_vars="prioridade",
        value_vars=["Dentro do SLA", "Fora do SLA"],
        var_name="situacao",
        value_name="percentual",
    )
    fig = px.bar(
        longo,
        x="prioridade",
        y="percentual",
        color="situacao",
        text="percentual",
        color_discrete_map=CORES_SLA,
        category_orders={"prioridade": ORDEM_PRIORIDADE},
        labels={"prioridade": "Prioridade", "percentual": "% dos chamados"},
    )
    fig.update_traces(texttemplate="%{text:.0f}%")
    fig.update_layout(barmode="stack", yaxis_range=[0, 100])
    return ajustar_layout(fig)


def grafico_analistas(por_analista: pd.DataFrame):
    fig = px.bar(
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
    fig.update_layout(yaxis={"categoryorder": "total ascending"})
    return ajustar_layout(fig, max(380, 26 * len(por_analista)))


# ---------------------------------------------------------------------------
# Tela
# ---------------------------------------------------------------------------


def formatar_pct(valor: float) -> str:
    return f"{valor:.1f}%".replace(".", ",")


def barra_lateral() -> None:
    with st.sidebar:
        st.header("ITSM")
        st.write(
            "Indicadores dos chamados de TI, lidos do banco de destino "
            "**db-tapra-144-6an-lais**."
        )
        st.write(
            "O banco é recarregado todo dia às **03:00** pela Azure Function "
            "`load_banco_destino`."
        )
        if st.button("🔄 Atualizar dados", use_container_width=True):
            consultar.clear()
            st.rerun()
        st.caption("Os dados ficam em cache por 10 minutos.")


def main() -> None:
    st.set_page_config(page_title="Dashboard ITSM", page_icon="📊", layout="wide")
    barra_lateral()

    st.title("📊 Dashboard de Chamados – ITSM")

    try:
        dados = carregar_dados()
    except (pyodbc.Error, KeyError, FileNotFoundError) as exc:
        st.error(
            "Não foi possível conectar no banco de destino. Confira o arquivo "
            "`.streamlit/secrets.toml` e se o seu IP está liberado no firewall "
            f"do SQL Server.\n\nDetalhe: {exc}"
        )
        st.stop()

    # --- Numeros principais --------------------------------------------------
    total = int(dados["total"]["total"].iloc[0])
    sla = dados["sla"].iloc[0]
    sla_total = int(sla["total"] or 0)
    dentro_sla = int(sla["dentro_sla"] or 0)
    fora_sla = sla_total - dentro_sla
    pct_sla = dentro_sla / sla_total * 100 if sla_total else 0

    por_status = dados["por_status"]
    em_aberto = int(
        por_status.loc[por_status["status"].isin(STATUS_EM_ABERTO), "chamados"].sum()
    )
    pct_aberto = em_aberto / total * 100 if total else 0

    por_analista = dados["por_analista"]
    sem_analista = total - int(por_analista["chamados"].sum())

    # --- Cartoes (ficam visiveis acima das abas) -----------------------------
    c1, c2, c3, c4 = st.columns(4)
    c1.metric(
        "Total de chamados",
        f"{total}",
        help="Quantidade de registros na tabela itsm.chamado.",
        border=True,
    )
    c2.metric(
        "Chamados em aberto",
        f"{em_aberto}",
        f"{formatar_pct(pct_aberto)} do total",
        delta_color="off",
        help="Status Aberto, Em andamento ou Pendente.",
        border=True,
    )
    c3.metric(
        "Dentro do SLA",
        formatar_pct(pct_sla),
        f"{dentro_sla} de {sla_total} chamados",
        delta_color="off",
        help="Chamados sem nenhum registro com fl_breach = 1 em itsm.chamado_sla.",
        border=True,
    )
    c4.metric(
        "Fora do SLA",
        f"{fora_sla}",
        f"{formatar_pct(100 - pct_sla)} do total",
        delta_color="off",
        help="Chamados em que o tempo decorrido passou da meta do SLA.",
        border=True,
    )

    aba_volume, aba_sla, aba_analistas = st.tabs(
        ["📈 Volume de chamados", "🎯 Prioridade e SLA", "👥 Analistas"]
    )

    # --- Aba 1: volume -------------------------------------------------------
    with aba_volume:
        col_mes, col_status = st.columns([3, 2])
        with col_mes:
            st.subheader("Chamados abertos por mês")
            st.plotly_chart(grafico_por_mes(dados["por_mes"]))
        with col_status:
            st.subheader("Chamados por status")
            st.plotly_chart(grafico_status(por_status))

    # --- Aba 2: prioridade e SLA ---------------------------------------------
    with aba_sla:
        col_prioridade, col_sla, col_sla_prioridade = st.columns(3)
        with col_prioridade:
            st.subheader("Chamados por prioridade")
            st.plotly_chart(grafico_prioridade(dados["por_prioridade"]))
        with col_sla:
            st.subheader("Cumprimento do SLA")
            st.plotly_chart(grafico_sla(dentro_sla, fora_sla))
        with col_sla_prioridade:
            st.subheader("SLA por prioridade")
            st.plotly_chart(grafico_sla_por_prioridade(dados["sla_prioridade"]))

    # --- Aba 3: analistas ----------------------------------------------------
    with aba_analistas:
        col_grafico, col_resumo = st.columns([3, 1])
        with col_grafico:
            st.subheader("Chamados x Analista")
            st.plotly_chart(grafico_analistas(por_analista))
        with col_resumo:
            st.subheader("Por nível")
            por_nivel = por_analista.groupby("nivel")["chamados"].sum()
            for nivel in ["N1", "N2", "N3"]:
                st.metric(f"Nível {nivel}", int(por_nivel.get(nivel, 0)), border=True)
            st.metric(
                "Sem analista",
                sem_analista,
                help="Chamados sem analista atribuído (id_analista_atual vazio).",
                border=True,
            )


main()
