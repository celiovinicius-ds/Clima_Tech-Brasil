import glob
import os
from datetime import datetime, timedelta, timezone
import requests
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(
    page_title="ClimaTech Brasil — Painel Climático",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Para adicionar um novo estado no futuro (ex: SP, DF, MT), basta adicionar aqui:
ESTADOS_CONFIG = {
    "GO": {
        "nome": "Goiás",
        "prefixo": "goias",
        "capital": "Goiânia",
        "total_municipios": 246,
        "codigo_uf": 52,
        "center": {"lat": -16.0, "lon": -49.6},
        "zoom": 5.6,
    },
    "TO": {
        "nome": "Tocantins",
        "prefixo": "tocantins",
        "capital": "Palmas",
        "total_municipios": 139,
        "codigo_uf": 17,
        "center": {"lat": -10.1, "lon": -48.3},
        "zoom": 5.3,
    },
}

# Paleta estilo meteorologia de TV (seco -> moderado -> chuvoso -> extremo)
ESCALA_CHUVA_JN = [
    [0.00, "#fef08a"],
    [0.15, "#86efac"],
    [0.32, "#22c55e"],
    [0.50, "#06b6d4"],
    [0.68, "#2563eb"],
    [0.84, "#7c3aed"],
    [1.00, "#ec4899"],
]

st.markdown(
    """
    <style>
    .stApp {
        background-color: #0e1117;
        color: #f8fafc;
    }
    .now-card {
        background: linear-gradient(135deg, #132238 0%, #161b22 100%);
        border: 1px solid #284264;
        border-radius: 14px;
        padding: 16px 20px;
        margin: 10px 0 8px 0;
        display: flex;
        flex-direction: column;
        gap: 6px;
    }
    .now-row-top {
        display: flex;
        flex-wrap: wrap;
        align-items: baseline;
        gap: 14px;
    }
    .now-temp {
        font-size: 2.35rem;
        font-weight: 800;
        color: #f8fafc;
        line-height: 1.05;
    }
    .now-feels {
        font-size: 0.98rem;
        color: #e2e8f0;
        font-weight: 500;
    }
    .now-feels strong {
        color: #f8fafc;
        font-weight: 700;
    }
    .now-cond {
        font-size: 1.06rem;
        color: #93c5fd;
        font-weight: 600;
        margin-top: 2px;
    }
    .now-line {
        font-size: 0.92rem;
        color: #cbd5e1;
        line-height: 1.45;
    }
    .now-line strong {
        color: #f8fafc;
    }
    .now-source {
        font-size: 0.74rem;
        color: #94a3b8;
        margin-top: 4px;
    }
    .kpi-card {
        background-color: #161b22;
        border: 1px solid #262c36;
        border-radius: 10px;
        padding: 16px 18px;
        margin-bottom: 12px;
    }
    .kpi-red    { border-left: 4px solid #ef4444; }
    .kpi-blue   { border-left: 4px solid #3b82f6; }
    .kpi-cyan   { border-left: 4px solid #06b6d4; }
    .kpi-purple { border-left: 4px solid #8b5cf6; }
    .kpi-label {
        font-size: 0.92rem;
        color: #cbd5e1;
        margin-bottom: 4px;
    }
    .kpi-value {
        font-size: 2rem;
        font-weight: 800;
        line-height: 1.15;
        margin-bottom: 4px;
    }
    .val-red    { color: #ef4444; }
    .val-blue   { color: #3b82f6; }
    .val-cyan   { color: #06b6d4; }
    .val-purple { color: #8b5cf6; }
    .kpi-sub {
        font-size: 0.80rem;
        color: #94a3b8;
    }
    .month-banner {
        background-color: #132a46;
        border: 1px solid #1e3a5f;
        border-radius: 8px;
        padding: 14px 16px;
        margin-bottom: 10px;
        font-size: 1.02rem;
        color: #60a5fa;
    }
    .month-banner strong {
        color: #93c5fd;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

MESES_PT = {
    1: "Janeiro", 2: "Fevereiro", 3: "Março", 4: "Abril",
    5: "Maio", 6: "Junho", 7: "Julho", 8: "Agosto",
    9: "Setembro", 10: "Outubro", 11: "Novembro", 12: "Dezembro",
}

CODIGOS_CHUVA = {51, 53, 55, 61, 63, 65, 80, 81, 82}
CODIGOS_TEMPESTADE = {95, 96, 99}


def _to_int_code(codigo):
    try:
        return int(codigo)
    except (TypeError, ValueError):
        return None


def _eh_dia(is_day) -> bool:
    if is_day is None or pd.isna(is_day):
        hora_br = datetime.now(timezone(timedelta(hours=-3))).hour
        return 6 <= hora_br < 18
    return int(is_day) == 1


def descrever_wmo(codigo, is_day=None, prob=None, prec=None) -> str:
    dia = _eh_dia(is_day)
    c = _to_int_code(codigo)
    p = float(prob) if prob is not None and pd.notna(prob) else 0.0
    v = float(prec) if prec is not None and pd.notna(prec) else 0.0

    # 1. Trovoada manda em tudo
    if c in (96, 99):
        return "⛈️⚡ Tempestade com potencial de granizo"
    if c == 95:
        return "⛈️ Tempestades isoladas com raios e trovões"

    # 2. Chance alta veta o sol / céu limpo
    if p >= 80:
        return "🌧️ Chuva"
    if p >= 60:
        return "🌦️ Pancadas de chuva na região" if dia else "🌧️ Pancadas de chuva na região"
    if p >= 40:
        return "🌥️ Possibilidade de chuva" if dia else "☁️ Possibilidade de chuva"

    # 3. Volume confirma
    if v > 0:
        return "🌧️ Chuva" if v >= 0.5 else ("🌦️ Chuva isolada" if dia else "🌧️ Chuva isolada")

    # Se volume == 0 e chance < 20%, não força chuva só pelo código
    if p < 20 and c in CODIGOS_CHUVA:
        return "⛅ Parcialmente nublado" if dia else "☁️ Parcialmente nublado"

    # 4. Dia e noite / código normal abaixo de 40%
    if c == 0:
        return "☀️ Céu limpo" if dia else "🌙 Céu limpo"
    if c == 1:
        return "🌤️ Poucas nuvens" if dia else "🌙 Poucas nuvens"
    if c == 2:
        return "⛅ Parcialmente nublado" if dia else "☁️🌙 Parcialmente nublado"
    if c == 3:
        return "☁️ Nublado"
    if c == 45:
        return "🌫️ Neblina"
    if c == 48:
        return "🌫️ Neblina densa"
    if c in (51, 53, 55, 80, 81):
        return "🌦️ Pancadas de chuva na região" if dia else "🌧️ Pancadas de chuva na região"
    if c in (61, 63):
        return "🌧️ Chuva"
    if c in (65, 82):
        return "🌧️ Chuva forte"

    return "⛅ Parcialmente nublado" if (20 <= p < 40 and dia) else ("☁️ Parcialmente nublado" if 20 <= p < 40 else ("🌤️ Tempo variável" if dia else "🌙 Tempo variável"))


def icone_wmo(codigo, is_day=1, prob=0, prec=0.0) -> str:
    dia = _eh_dia(is_day)
    c = _to_int_code(codigo)
    p = float(prob) if prob is not None and pd.notna(prob) else 0.0
    v = float(prec) if prec is not None and pd.notna(prec) else 0.0

    # 1. Trovoada manda em tudo
    if c in CODIGOS_TEMPESTADE:
        return "⛈️"

    # 2. Chance alta veta o sol (dia e noite)
    if p >= 80:
        return "🌧️"
    if p >= 60:
        return "🌦️" if dia else "🌧️"
    if p >= 40:
        return "🌥️" if dia else "☁️"

    # 3. Volume confirma
    if v > 0:
        return "🌧️" if (v >= 0.5 or not dia) else "🌦️"

    # Se volume == 0 e chance < 20%, não força chuva só pelo código
    if p < 20 and c in CODIGOS_CHUVA:
        return "⛅" if dia else "☁️"

    # 4. Dia e noite abaixo de 40%
    if 20 <= p < 40 and c in (0, 1, None):
        return "⛅" if dia else "☁️"

    if c == 0:
        return "☀️" if dia else "🌙"
    if c == 1:
        return "🌤️" if dia else "🌙"
    if c == 2:
        return "⛅" if dia else "☁️"
    if c == 3:
        return "☁️"
    if c in (45, 48):
        return "🌫️"
    if c in (51, 53, 55, 80, 81):
        return "🌦️" if dia else "🌧️"
    if c in (61, 63, 65):
        return "🌧️"
    if c == 82:
        return "⛈️"
    return "🌤️" if dia else "🌙"


def classificar_uv(uv_val: float) -> str:
    if uv_val < 3:
        return "Baixo"
    if uv_val < 6:
        return "Moderado"
    if uv_val < 8:
        return "Alto"
    if uv_val < 11:
        return "Muito alto"
    return "Extremo"


def configurar_eixo_x_data(df_serie: pd.DataFrame) -> dict:
    """Evita labels tipo 23:59:59.9995 quando o ano só tem 1 ou poucos dias."""
    datas_validas = df_serie["data"].dropna()
    if datas_validas.empty:
        return dict(tickformat="%d/%m/%Y")
    qtd = datas_validas.nunique()
    if qtd <= 7:
        d_min = datas_validas.min() - pd.Timedelta(days=1)
        d_max = datas_validas.max() + pd.Timedelta(days=1)
        return dict(
            range=[d_min, d_max],
            tickformat="%d/%m/%Y",
            dtick=86400000,
        )
    return dict(tickformat="%d/%m")


def pasta_estado(uf: str) -> str:
    return f"dados/{uf.lower()}"


@st.cache_data(ttl=300)
def carregar_municipios(uf: str) -> pd.DataFrame:
    prefixo = ESTADOS_CONFIG[uf]["prefixo"]
    caminho = f"{pasta_estado(uf)}/municipios_{prefixo}.csv"
    df = pd.read_csv(caminho)
    if "municipio" in df.columns and "nome" not in df.columns:
        df["nome"] = df["municipio"]
    return df


@st.cache_data(ttl=86400)
def carregar_geojson_estado(codigo_uf: int) -> dict:
    url = (
        f"https://servicodados.ibge.gov.br/api/v3/malhas/estados/{codigo_uf}"
        "?formato=application/vnd.geo+json&qualidade=minima&intrarregiao=municipio"
    )
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    return r.json()


def formatar_titulo_filtros(cfg: dict, total_cadastrados: int) -> str:
    oficiais = cfg["total_municipios"]
    extras = max(0, total_cadastrados - oficiais)
    if extras == 1:
        return f"Filtros — {cfg['nome']} ({oficiais} municípios + 1 distrito)"
    if extras > 1:
        return f"Filtros — {cfg['nome']} ({oficiais} municípios + {extras} distritos)"
    return f"Filtros — {cfg['nome']} ({total_cadastrados} municípios)"


def listar_anos_disponiveis(uf: str):
    prefixo = ESTADOS_CONFIG[uf]["prefixo"]
    base_hist = f"{pasta_estado(uf)}/historico"
    anos = set()
    for arq in glob.glob(f"{base_hist}/clima_{prefixo}_*.csv.gz"):
        ano_str = os.path.basename(arq).replace(f"clima_{prefixo}_", "").replace(".csv.gz", "")
        if ano_str.isdigit():
            anos.add(int(ano_str))
    for arq in glob.glob(f"{base_hist}/tmp/*_lote_*.csv.gz"):
        ano_str = os.path.basename(arq).split("_lote_")[0]
        if ano_str.isdigit():
            anos.add(int(ano_str))
    for arq in glob.glob(f"{base_hist}/tmp/*_chunk_*.csv.gz"):
        ano_str = os.path.basename(arq).split("_chunk_")[0]
        if ano_str.isdigit():
            anos.add(int(ano_str))
    return sorted(anos, reverse=True)


@st.cache_data(ttl=300)
def carregar_ano(uf: str, ano: int) -> pd.DataFrame:
    prefixo = ESTADOS_CONFIG[uf]["prefixo"]
    base_hist = f"{pasta_estado(uf)}/historico"
    arq_completo = f"{base_hist}/clima_{prefixo}_{ano}.csv.gz"
    if os.path.exists(arq_completo):
        df = pd.read_csv(arq_completo)
    else:
        lotes = sorted(
            glob.glob(f"{base_hist}/tmp/{ano}_lote_*.csv.gz")
            + glob.glob(f"{base_hist}/tmp/{ano}_chunk_*.csv.gz")
        )
        df = pd.concat([pd.read_csv(l) for l in lotes], ignore_index=True)

    if "time" in df.columns and "data" not in df.columns:
        df["data"] = pd.to_datetime(df["time"])
    else:
        df["data"] = pd.to_datetime(df["data"])

    if "municipio" in df.columns and "nome_municipio" not in df.columns:
        df["nome_municipio"] = df["municipio"]
    elif "nome" in df.columns and "nome_municipio" not in df.columns:
        df["nome_municipio"] = df["nome"]

    df["mes"] = df["data"].dt.month
    return df


@st.cache_data(ttl=300)
def carregar_clima_atual_local(uf: str):
    caminho = f"{pasta_estado(uf)}/clima_atual.csv"
    if not os.path.exists(caminho):
        return None
    return pd.read_csv(caminho)


@st.cache_data(ttl=300)
def carregar_previsao_24h_local(uf: str):
    caminho = f"{pasta_estado(uf)}/previsao_24h.csv"
    if not os.path.exists(caminho):
        return None
    return pd.read_csv(caminho)


@st.cache_data(ttl=300)
def carregar_previsao_local(uf: str):
    caminho_14 = f"{pasta_estado(uf)}/previsao_14dias.csv"
    if os.path.exists(caminho_14):
        return pd.read_csv(caminho_14), 14
    caminho_7 = f"{pasta_estado(uf)}/previsao_7dias.csv"
    if os.path.exists(caminho_7):
        return pd.read_csv(caminho_7), 7
    return None, 0


@st.cache_data(ttl=600)
def buscar_clima_atual_ao_vivo(lat: float, lon: float):
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m,is_day",
        "hourly": "precipitation_probability,uv_index",
        "forecast_hours": 1,
        "daily": "temperature_2m_max,temperature_2m_min",
        "forecast_days": 2,
        "timezone": "America/Sao_Paulo",
    }
    r = requests.get(url, params=params, timeout=10)
    r.raise_for_status()
    dados = r.json()
    cur = dados["current"]
    hourly = dados.get("hourly", {})
    prob = hourly.get("precipitation_probability", [None])[0]
    uv = hourly.get("uv_index", [None])[0]
    daily = dados.get("daily", {})
    maxs = daily.get("temperature_2m_max", [None])
    mins = daily.get("temperature_2m_min", [None])

    hora_br = datetime.now(timezone(timedelta(hours=-3))).hour
    t_max = maxs[0] if maxs else None
    if hora_br >= 16 and len(mins) > 1 and mins[1] is not None:
        t_min = mins[1]
    else:
        t_min = mins[0] if mins else None

    return {
        "temp": cur.get("temperature_2m"),
        "sensacao": cur.get("apparent_temperature"),
        "t_max": t_max,
        "t_min": t_min,
        "umidade": cur.get("relative_humidity_2m"),
        "chuva": cur.get("precipitation"),
        "prob": prob,
        "wmo": cur.get("weather_code"),
        "vento": cur.get("wind_speed_10m"),
        "uv": uv,
        "is_day": cur.get("is_day"),
        "origem": "ao vivo (Open-Meteo)",
    }


@st.cache_data(ttl=600)
def buscar_previsao_24h(lat: float, lon: float) -> dict:
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": "temperature_2m,precipitation_probability,precipitation,weather_code,is_day",
        "daily": "sunrise,sunset",
        "forecast_days": 2,
        "timezone": "America/Sao_Paulo",
    }
    r = requests.get(url, params=params, timeout=12)
    r.raise_for_status()
    return r.json()


def obter_previsao_24h(uf: str, info_cidade):
    try:
        return buscar_previsao_24h(float(info_cidade["latitude"]), float(info_cidade["longitude"]))
    except Exception:
        df_local = carregar_previsao_24h_local(uf)
        if df_local is None:
            return None
        df_c = df_local[df_local["codigo_ibge"] == info_cidade["codigo_ibge"]].sort_values("time")
        if df_c.empty:
            return None
        daily = {}
        if "sunrise" in df_c.columns and df_c["sunrise"].notna().any():
            daily["sunrise"] = df_c["sunrise"].dropna().unique().tolist()
        if "sunset" in df_c.columns and df_c["sunset"].notna().any():
            daily["sunset"] = df_c["sunset"].dropna().unique().tolist()
        return {
            "hourly": {
                "time": df_c["time"].astype(str).tolist(),
                "temperature_2m": df_c["temperature_2m"].tolist(),
                "precipitation_probability": df_c["precipitation_probability"].tolist(),
                "precipitation": df_c["precipitation"].tolist() if "precipitation" in df_c.columns else [0.0] * len(df_c),
                "weather_code": df_c["weather_code"].tolist(),
                "is_day": df_c["is_day"].tolist() if "is_day" in df_c.columns else [1] * len(df_c),
            },
            "daily": daily,
        }


def montar_html_previsao_24h(dados: dict) -> str:
    hourly = dados.get("hourly", {})
    daily = dados.get("daily", {})
    times = hourly.get("time", [])
    temps = hourly.get("temperature_2m", [])
    probs = hourly.get("precipitation_probability", [])
    precs = hourly.get("precipitation", [])
    wmos = hourly.get("weather_code", [])
    is_days = hourly.get("is_day", [])

    agora_br = datetime.now(timezone(timedelta(hours=-3))).replace(
        minute=0, second=0, microsecond=0, tzinfo=None
    )
    fim_br = agora_br + timedelta(hours=23)

    itens = []
    for i, t_str in enumerate(times):
        dt = datetime.fromisoformat(t_str)
        if agora_br <= dt <= fim_br:
            itens.append({
                "dt": dt,
                "tipo": "hora",
                "label_hora": dt.strftime("%H:%M"),
                "temp": float(temps[i]) if i < len(temps) and temps[i] is not None and pd.notna(temps[i]) else None,
                "prob": int(probs[i]) if i < len(probs) and probs[i] is not None and pd.notna(probs[i]) else 0,
                "prec": float(precs[i]) if i < len(precs) and precs[i] is not None and pd.notna(precs[i]) else 0.0,
                "wmo": wmos[i] if i < len(wmos) else None,
                "is_day": is_days[i] if i < len(is_days) else 1,
            })

    if not itens:
        return ""

    # Insere Nascer-do-sol e Pôr-do-sol na posição cronológica exata
    eventos_sol = []
    for sr in daily.get("sunrise", []):
        dt_sr = datetime.fromisoformat(str(sr))
        if agora_br <= dt_sr <= fim_br:
            eventos_sol.append({
                "dt": dt_sr,
                "tipo": "sol",
                "label_hora": dt_sr.strftime("%H:%M"),
                "icone": "🌅",
                "texto": "Nascer",
            })
    for ss in daily.get("sunset", []):
        dt_ss = datetime.fromisoformat(str(ss))
        if agora_br <= dt_ss <= fim_br:
            eventos_sol.append({
                "dt": dt_ss,
                "tipo": "sol",
                "label_hora": dt_ss.strftime("%H:%M"),
                "icone": "🌇",
                "texto": "Pôr-do-sol",
            })

    linha_tempo = sorted(itens + eventos_sol, key=lambda x: x["dt"])

    # Título e ícone saem da mesma regra de negócio
    primeiras_12 = itens[:12]
    temps_24 = [x["temp"] for x in itens if x["temp"] is not None]
    min_24 = round(min(temps_24)) if temps_24 else None
    tem_trovoada = any(_to_int_code(x["wmo"]) in CODIGOS_TEMPESTADE for x in primeiras_12)
    tem_chuva_forte = any(_to_int_code(x["wmo"]) in (65, 82) or x["prec"] >= 5.0 for x in primeiras_12)
    max_prob_12 = max((x["prob"] for x in primeiras_12), default=0)

    if tem_trovoada:
        resumo = "Tempestades previstas nas próximas horas."
    elif tem_chuva_forte:
        resumo = "Chuva forte prevista nas próximas horas."
    elif max_prob_12 >= 60:
        resumo = "Pancadas de chuva previstas."
    elif max_prob_12 >= 40:
        resumo = "Possibilidade de chuva nas próximas horas."
    else:
        resumo = "Tempo firme nas próximas horas."

    if min_24 is not None:
        if agora_br.hour >= 16:
            resumo += f" Mínima de {min_24}°C esta madrugada."
        else:
            resumo += f" Mínima de {min_24}°C nas próximas 24h."

    # Geometria das colunas e da curva SVG
    col_w = 68
    total_w = len(linha_tempo) * col_w
    svg_h = 84
    pad_top = 28
    pad_bot = 16

    t_vals = [x["temp"] for x in itens if x["temp"] is not None]
    t_min = min(t_vals) if t_vals else 0
    t_max = max(t_vals) if t_vals else 1
    amplitude = max(t_max - t_min, 1.0)

    pontos = []
    cols_html = []
    for idx, item in enumerate(linha_tempo):
        cx = idx * col_w + col_w / 2
        if item["tipo"] == "hora":
            ico = icone_wmo(item["wmo"], item["is_day"], prob=item["prob"], prec=item["prec"])
            prob_cor = "#93c5fd" if item["prob"] >= 40 else "#cbd5e1"
            sub_txt = f"☂ {item['prob']}%"
            cols_html.append(
                f'<div class="col">'
                f'<div class="hora">{item["label_hora"]}</div>'
                f'<div class="icone">{ico}</div>'
                f'<div class="sub" style="color:{prob_cor};">{sub_txt}</div>'
                f'</div>'
            )
            if item["temp"] is not None:
                norm = (item["temp"] - t_min) / amplitude
                cy = (svg_h - pad_bot) - norm * (svg_h - pad_top - pad_bot)
                pontos.append((cx, cy, round(item["temp"])))
        else:
            cols_html.append(
                f'<div class="col">'
                f'<div class="hora">{item["label_hora"]}</div>'
                f'<div class="icone">{item["icone"]}</div>'
                f'<div class="sub sol-txt">{item["texto"]}</div>'
                f'</div>'
            )

    svg_elems = []
    if len(pontos) >= 2:
        d_parts = [f"M {pontos[0][0]:.1f} {pontos[0][1]:.1f}"]
        for i in range(1, len(pontos)):
            x0, y0, _ = pontos[i - 1]
            x1, y1, _ = pontos[i]
            mx = (x0 + x1) / 2
            d_parts.append(f"C {mx:.1f} {y0:.1f}, {mx:.1f} {y1:.1f}, {x1:.1f} {y1:.1f}")
        path_d = " ".join(d_parts)
        svg_elems.append(
            f'<path d="{path_d}" fill="none" stroke="rgba(226,232,240,0.65)" stroke-width="2.2" stroke-linecap="round"/>'
        )

    for cx, cy, t_int in pontos:
        svg_elems.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.8" fill="#f8fafc" stroke="#162231" stroke-width="1.4"/>'
            f'<text x="{cx:.1f}" y="{cy - 10:.1f}" text-anchor="middle" fill="#f8fafc" font-size="13" font-weight="700" font-family="system-ui, sans-serif">{t_int}°</text>'
        )

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
    <meta charset="utf-8" />
    <style>
      * {{ box-sizing: border-box; margin: 0; padding: 0; }}
      body {{
        background: transparent;
        font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        color: #f8fafc;
        overflow: hidden;
      }}
      .card {{
        background: linear-gradient(135deg, #1b2838 0%, #151e2b 100%);
        border: 1px solid #284264;
        border-radius: 14px;
        padding: 14px 16px 10px 16px;
      }}
      .titulo {{
        font-size: 15px;
        font-weight: 700;
        color: #f1f5f9;
        padding-bottom: 10px;
        border-bottom: 1px solid rgba(148, 163, 184, 0.22);
        margin-bottom: 10px;
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 8px;
      }}
      .dica {{
        font-size: 11px;
        font-weight: 500;
        color: #94a3b8;
        white-space: nowrap;
      }}
      .scroller {{
        overflow-x: auto;
        -webkit-overflow-scrolling: touch;
        padding-bottom: 6px;
      }}
      .scroller::-webkit-scrollbar {{
        height: 5px;
      }}
      .scroller::-webkit-scrollbar-track {{
        background: rgba(15, 23, 42, 0.4);
        border-radius: 99px;
      }}
      .scroller::-webkit-scrollbar-thumb {{
        background: rgba(148, 163, 184, 0.4);
        border-radius: 99px;
      }}
      .inner {{
        width: {total_w}px;
      }}
      .cols {{
        display: flex;
        width: {total_w}px;
      }}
      .col {{
        width: {col_w}px;
        flex: 0 0 {col_w}px;
        text-align: center;
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 6px;
      }}
      .hora {{
        font-size: 12.5px;
        color: #cbd5e1;
        font-weight: 500;
      }}
      .icone {{
        font-size: 22px;
        line-height: 1.1;
      }}
      .sub {{
        font-size: 12px;
        font-weight: 600;
        color: #cbd5e1;
      }}
      .sol-txt {{
        font-size: 11.5px;
        color: #fde68a;
        font-weight: 600;
      }}
      .curva {{
        display: block;
        margin-top: 2px;
      }}
    </style>
    </head>
    <body>
      <div class="card">
        <div class="titulo">
          <span>{resumo}</span>
          <span class="dica">24h · arraste →</span>
        </div>
        <div class="scroller">
          <div class="inner">
            <div class="cols">{''.join(cols_html)}</div>
            <svg class="curva" width="{total_w}" height="{svg_h}" viewBox="0 0 {total_w} {svg_h}">
              {''.join(svg_elems)}
            </svg>
          </div>
        </div>
      </div>
    </body>
    </html>
    """


def obter_tempo_agora(uf: str, info_cidade):
    try:
        return buscar_clima_atual_ao_vivo(float(info_cidade["latitude"]), float(info_cidade["longitude"]))
    except Exception:
        df_local = carregar_clima_atual_local(uf)
        if df_local is None:
            return None
        linhas = df_local[df_local["codigo_ibge"] == info_cidade["codigo_ibge"]]
        if linhas.empty:
            return None
        row = linhas.iloc[0]

        t_max, t_min = None, None
        df_prev, _ = carregar_previsao_local(uf)
        if df_prev is not None:
            p_cid = df_prev[df_prev["codigo_ibge"] == info_cidade["codigo_ibge"]].sort_values("data")
            if not p_cid.empty:
                t_max = p_cid.iloc[0].get("temperature_2m_max")
                t_min = p_cid.iloc[0].get("temperature_2m_min")

        return {
            "temp": row.get("temperature_2m"),
            "sensacao": row.get("apparent_temperature"),
            "t_max": t_max,
            "t_min": t_min,
            "umidade": row.get("relative_humidity_2m"),
            "chuva": row.get("precipitation"),
            "prob": row.get("precipitation_probability"),
            "wmo": row.get("weather_code"),
            "vento": row.get("wind_speed_10m"),
            "uv": row.get("uv_index") if "uv_index" in row else None,
            "is_day": row.get("is_day") if "is_day" in row else None,
            "origem": f"atualizado pelo robô em {row.get('atualizado_em', '')}",
        }


@st.cache_data(ttl=3600)
def buscar_previsao_14dias(lat: float, lon: float) -> pd.DataFrame:
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,wind_speed_10m_max",
        "forecast_days": 14,
        "timezone": "America/Sao_Paulo",
    }
    r = requests.get(url, params=params, timeout=20)
    r.raise_for_status()
    df_p = pd.DataFrame(r.json()["daily"])
    df_p["time"] = pd.to_datetime(df_p["time"]).dt.strftime("%d/%m/%Y")
    return df_p


def agregar_chuva_mapa(df_ano: pd.DataFrame, municipios: pd.DataFrame, modo_chuva: str, mes_mapa: int) -> pd.DataFrame:
    df_f = df_ano if mes_mapa == 0 else df_ano[df_ano["mes"] == mes_mapa]
    df_f = df_f.copy()
    df_f["cod_str"] = df_f["codigo_ibge"].astype(str).str.strip().str.split(".").str[0]

    tem_om = "rain_sum" in df_f.columns and df_f["rain_sum"].notna().any()
    df_f["p_merge"] = pd.to_numeric(df_f["precipitation_sum"], errors="coerce").fillna(0.0)
    df_f["p_om"] = (
        pd.to_numeric(df_f["rain_sum"], errors="coerce").fillna(df_f["p_merge"])
        if tem_om
        else df_f["p_merge"]
    )

    if modo_chuva == "Open-Meteo" and tem_om:
        df_f["chuva_sel"] = df_f["p_om"]
        df_f["fonte_sel"] = "Open-Meteo"
    elif modo_chuva == "INPE/MERGE":
        df_f["chuva_sel"] = df_f["p_merge"]
        df_f["fonte_sel"] = "INPE/MERGE"
    else:
        somas = df_f.groupby("cod_str", as_index=False).agg(
            soma_m=("p_merge", "sum"),
            soma_o=("p_om", "sum"),
        )
        usar_om = set(somas.loc[somas["soma_o"] > somas["soma_m"], "cod_str"]) if tem_om else set()
        mask_om = df_f["cod_str"].isin(usar_om)
        df_f["chuva_sel"] = df_f["p_merge"]
        df_f.loc[mask_om, "chuva_sel"] = df_f.loc[mask_om, "p_om"]
        df_f["fonte_sel"] = "INPE/MERGE"
        df_f.loc[mask_om, "fonte_sel"] = "Open-Meteo"

    agg = df_f.groupby("cod_str", as_index=False).agg(
        acumulado=("chuva_sel", "sum"),
        maior_diaria=("chuva_sel", "max"),
        dias_chuva=("chuva_sel", lambda s: int((s >= 1.0).sum())),
        fonte=("fonte_sel", "first"),
    )

    mun = municipios.copy()
    mun["cod_str"] = mun["codigo_ibge"].astype(str).str.strip().str.split(".").str[0]
    res = agg.merge(mun[["cod_str", "nome", "latitude", "longitude"]], on="cod_str", how="left")
    res["eh_distrito"] = res["cod_str"].str.len() > 7
    res["tipo"] = res["eh_distrito"].map({True: "Distrito", False: "Município"})
    return res


# --- Sidebar: seletor de Estado (ClimaTech Brasil) ---
st.sidebar.header("🌎 ClimaTech Brasil")
ufs_disponiveis = list(ESTADOS_CONFIG.keys())
uf_sel = st.sidebar.selectbox(
    "Estado",
    ufs_disponiveis,
    index=0,
    format_func=lambda u: f"{ESTADOS_CONFIG[u]['nome']} ({u})",
)
cfg = ESTADOS_CONFIG[uf_sel]

municipios = carregar_municipios(uf_sel)
anos_disponiveis = listar_anos_disponiveis(uf_sel)

if not anos_disponiveis:
    st.warning(
        f"Nenhum dado histórico encontrado em `{pasta_estado(uf_sel)}/historico/`. "
        f"Rode `python scripts/02_baixar_historico.py {uf_sel}` primeiro."
    )
    st.stop()

st.sidebar.header(formatar_titulo_filtros(cfg, len(municipios)))
ano_sel = st.sidebar.selectbox("Ano", anos_disponiveis, index=0)

df_ano = carregar_ano(uf_sel, ano_sel)
cidades_no_ano = sorted(df_ano["nome_municipio"].unique())
capital = cfg["capital"]
idx_padrao = cidades_no_ano.index(capital) if capital in cidades_no_ano else 0
cidade_sel = st.sidebar.selectbox("Município / Distrito", cidades_no_ano, index=idx_padrao)

modo_chuva = st.sidebar.radio(
    "Fonte da chuva",
    ["Automático (maior anual)", "INPE/MERGE", "Open-Meteo"],
    index=0,
)

if len(cidades_no_ano) < len(municipios):
    st.sidebar.info(f"Ano {ano_sel} em coleta ({len(cidades_no_ano)}/{len(municipios)} locais disponíveis).")

info_cidade = municipios[municipios["nome"] == cidade_sel].iloc[0]
df_cid = df_ano[df_ano["codigo_ibge"] == info_cidade["codigo_ibge"]].sort_values("data").copy()

# Remove dias ainda não publicados pelo ERA5 (onde todas as temperaturas vieram None/NaN)
df_cid = df_cid.dropna(subset=["temperature_2m_max", "temperature_2m_min", "temperature_2m_mean"], how="all")

if df_cid.empty:
    st.warning(f"Não há dados válidos para {cidade_sel} em {ano_sel}.")
    st.stop()

chuva_merge_ano = df_cid["precipitation_sum"].sum()
tem_om = "rain_sum" in df_cid.columns and df_cid["rain_sum"].notna().any()
chuva_om_ano = df_cid["rain_sum"].sum() if tem_om else None

if modo_chuva == "Open-Meteo" and tem_om:
    fonte_chuva = "Open-Meteo"
    df_cid["chuva_ativa"] = df_cid["rain_sum"].fillna(df_cid["precipitation_sum"])
    sub_chuva = f"Fonte: Open-Meteo<br>INPE/MERGE: {chuva_merge_ano:.1f} mm"
elif modo_chuva == "INPE/MERGE":
    fonte_chuva = "INPE/MERGE"
    df_cid["chuva_ativa"] = df_cid["precipitation_sum"]
    if tem_om:
        sub_chuva = f"Fonte: INPE/MERGE<br>Open-Meteo: {chuva_om_ano:.1f} mm"
    else:
        sub_chuva = f"Total anual em {ano_sel}"
else:
    if tem_om and chuva_om_ano > chuva_merge_ano:
        fonte_chuva = "Open-Meteo"
        df_cid["chuva_ativa"] = df_cid["rain_sum"].fillna(df_cid["precipitation_sum"])
        sub_chuva = f"Fonte: Open-Meteo<br>INPE/MERGE: {chuva_merge_ano:.1f} mm"
    else:
        fonte_chuva = "INPE/MERGE"
        df_cid["chuva_ativa"] = df_cid["precipitation_sum"]
        if tem_om:
            sub_chuva = f"Fonte: INPE/MERGE<br>Open-Meteo: {chuva_om_ano:.1f} mm"
        else:
            sub_chuva = f"Total anual em {ano_sel}"

st.title(f"📊 ClimaTech Brasil: {cidade_sel} - {uf_sel} ({ano_sel})")
st.caption(
    "Monitoramento meteorológico consolidado: temperatura, vento e radiação via **ERA5-Seamless (Open-Meteo)** "
    "e precipitação com comparação entre **CPTEC/INPE MERGE** e **Open-Meteo** (troque a fonte no menu lateral)."
)

# Card Tempo Agora (layout vertical mobile-first com dia/noite + Índice UV)
agora = obter_tempo_agora(uf_sel, info_cidade)
if agora and pd.notna(agora.get("temp")):
    condicao = descrever_wmo(
        agora.get("wmo"),
        agora.get("is_day"),
        prob=agora.get("prob"),
        prec=agora.get("chuva"),
    )
    sens_txt = (
        f"🌡️ Sensação térmica: <strong>{float(agora['sensacao']):.1f} °C</strong>"
        if pd.notna(agora.get("sensacao"))
        else ""
    )
    max_min_txt = ""
    if pd.notna(agora.get("t_max")) and pd.notna(agora.get("t_min")):
        max_min_txt = (
            f"↑ Máx: <strong>{float(agora['t_max']):.1f} °C</strong> · "
            f"↓ Mín: <strong>{float(agora['t_min']):.1f} °C</strong>"
        )
    umid_txt = (
        f"💧 Umidade: <strong>{float(agora['umidade']):.0f}%</strong>"
        if pd.notna(agora.get("umidade"))
        else ""
    )
    partes_linha4 = []
    if pd.notna(agora.get("prob")):
        partes_linha4.append(f"🌧️ Chance de chuva: <strong>{float(agora['prob']):.0f}%</strong>")
    if pd.notna(agora.get("vento")):
        partes_linha4.append(f"💨 Vento: <strong>{float(agora['vento']):.1f} km/h</strong>")
    linha4_txt = " · ".join(partes_linha4)

    uv_txt = ""
    if pd.notna(agora.get("uv")):
        uv_val = float(agora["uv"])
        uv_cat = classificar_uv(uv_val)
        uv_txt = f"☀️ Índice UV: <strong>{uv_val:.0f} ({uv_cat})</strong>"

    linhas_extra = ""
    if max_min_txt:
        linhas_extra += f'<div class="now-line">{max_min_txt}</div>'
    if umid_txt:
        linhas_extra += f'<div class="now-line">{umid_txt}</div>'
    if linha4_txt:
        linhas_extra += f'<div class="now-line">{linha4_txt}</div>'
    if uv_txt:
        linhas_extra += f'<div class="now-line">{uv_txt}</div>'

    st.markdown(
        f"""
        <div class="now-card">
          <div class="now-row-top">
            <span class="now-temp">{float(agora['temp']):.1f} °C</span>
            <span class="now-feels">{sens_txt}</span>
          </div>
          <div class="now-cond">{condicao}</div>
          {linhas_extra}
          <div class="now-source">Tempo agora em {cidade_sel} ({uf_sel}) · {agora['origem']}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

# Card Previsão 24h rolável (ao vivo com fallback local)
dados_24h = obter_previsao_24h(uf_sel, info_cidade)
if dados_24h:
    html_24h = montar_html_previsao_24h(dados_24h)
    if html_24h:
        components.html(html_24h, height=232, scrolling=False)

row_max = df_cid.loc[df_cid["temperature_2m_max"].idxmax()]
row_min = df_cid.loc[df_cid["temperature_2m_min"].idxmin()]
chuva_total = df_cid["chuva_ativa"].sum()
row_chuva = df_cid.loc[df_cid["chuva_ativa"].idxmax()]

c1, c2, c3, c4 = st.columns(4)
with c1:
    st.markdown(
        f"""
        <div class="kpi-card kpi-red">
          <div class="kpi-label">🌡️ Temp. Máxima Absoluta</div>
          <div class="kpi-value val-red">{row_max['temperature_2m_max']:.1f} °C</div>
          <div class="kpi-sub">Registrada em: {row_max['data'].strftime('%d/%m/%Y')}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with c2:
    st.markdown(
        f"""
        <div class="kpi-card kpi-blue">
          <div class="kpi-label">❄️ Temp. Mínima Absoluta</div>
          <div class="kpi-value val-blue">{row_min['temperature_2m_min']:.1f} °C</div>
          <div class="kpi-sub">Registrada em: {row_min['data'].strftime('%d/%m/%Y')}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with c3:
    st.markdown(
        f"""
        <div class="kpi-card kpi-cyan">
          <div class="kpi-label">🌧️ Precipitação Acumulada</div>
          <div class="kpi-value val-cyan">{chuva_total:.1f} mm</div>
          <div class="kpi-sub">{sub_chuva}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with c4:
    st.markdown(
        f"""
        <div class="kpi-card kpi-purple">
          <div class="kpi-label">⛈️ Maior Chuva Diária</div>
          <div class="kpi-value val-purple">{row_chuva['chuva_ativa']:.1f} mm</div>
          <div class="kpi-sub">Registrada em: {row_chuva['data'].strftime('%d/%m/%Y')}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

st.divider()

eixo_x_cfg = configurar_eixo_x_data(df_cid)
modo_linha = "lines+markers" if df_cid["data"].nunique() <= 7 else "lines"

tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "📈 Temperaturas",
    "🌧️ Precipitação Diária",
    "💨 Vento & Radiação",
    "🔮 Previsão 14 Dias",
    "🗺️ Mapa de Chuvas",
])

with tab1:
    fig_temp = go.Figure()
    fig_temp.add_trace(go.Scatter(
        x=df_cid["data"], y=df_cid["temperature_2m_max"],
        name="Máxima (°C)", mode=modo_linha, line=dict(color="#ef4444", width=2)
    ))
    fig_temp.add_trace(go.Scatter(
        x=df_cid["data"], y=df_cid["temperature_2m_mean"],
        name="Média (°C)", mode=modo_linha, line=dict(color="#f59e0b", width=1.5, dash="dot")
    ))
    fig_temp.add_trace(go.Scatter(
        x=df_cid["data"], y=df_cid["temperature_2m_min"],
        name="Mínima (°C)", mode=modo_linha, line=dict(color="#3b82f6", width=2)
    ))
    fig_temp.update_layout(
        title=dict(text=f"Variação Térmica Diária ({ano_sel})", y=0.96),
        xaxis=eixo_x_cfg,
        template="plotly_dark",
        paper_bgcolor="#0e1117",
        plot_bgcolor="#0e1117",
        height=400,
        margin=dict(l=10, r=10, t=75, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    st.plotly_chart(fig_temp, use_container_width=True)

with tab2:
    fig_chuva = go.Figure()
    fig_chuva.add_trace(go.Bar(
        x=df_cid["data"], y=df_cid["chuva_ativa"],
        name=f"Chuva ({fonte_chuva})", marker_color="#06b6d4"
    ))
    fig_chuva.update_layout(
        title=f"Precipitação Diária em {cidade_sel} - {uf_sel} ({ano_sel}) — {fonte_chuva}",
        xaxis=eixo_x_cfg,
        template="plotly_dark",
        paper_bgcolor="#0e1117",
        plot_bgcolor="#0e1117",
        height=380,
        margin=dict(l=10, r=10, t=55, b=10),
    )
    st.plotly_chart(fig_chuva, use_container_width=True)

with tab3:
    fig_vento = go.Figure()
    fig_vento.add_trace(go.Scatter(
        x=df_cid["data"], y=df_cid["wind_speed_10m_max"],
        name="Vento Máx (km/h)", mode=modo_linha, line=dict(color="#22c55e", width=1.8)
    ))
    fig_vento.update_layout(
        title=f"Velocidade Máxima do Vento ({ano_sel})",
        xaxis=eixo_x_cfg,
        yaxis_title="km/h",
        template="plotly_dark",
        paper_bgcolor="#0e1117",
        plot_bgcolor="#0e1117",
        height=330,
        margin=dict(l=10, r=10, t=55, b=10),
    )
    st.plotly_chart(fig_vento, use_container_width=True)

    if "shortwave_radiation_sum" in df_cid.columns and df_cid["shortwave_radiation_sum"].notna().any():
        fig_rad = go.Figure()
        fig_rad.add_trace(go.Scatter(
            x=df_cid["data"], y=df_cid["shortwave_radiation_sum"],
            name="Radiação Solar (MJ/m²)", mode=modo_linha,
            line=dict(color="#f59e0b", width=1.8),
            fill="tozeroy", fillcolor="rgba(245, 158, 11, 0.14)",
        ))
        fig_rad.update_layout(
            title=f"Radiação Solar Diária ({ano_sel})",
            xaxis=eixo_x_cfg,
            yaxis_title="MJ/m²",
            template="plotly_dark",
            paper_bgcolor="#0e1117",
            plot_bgcolor="#0e1117",
            height=330,
            margin=dict(l=10, r=10, t=55, b=10),
        )
        st.plotly_chart(fig_rad, use_container_width=True)
    else:
        st.info("Não há dados de radiação solar disponíveis para este período.")

with tab4:
    config_prev = {
        "Máx (°C)": st.column_config.NumberColumn(format="%.1f"),
        "Mín (°C)": st.column_config.NumberColumn(format="%.1f"),
        "Chuva (mm)": st.column_config.NumberColumn(format="%.1f"),
        "Chance Chuva (%)": st.column_config.NumberColumn(format="%.0f%%"),
        "Vento Máx (km/h)": st.column_config.NumberColumn(format="%.1f"),
    }
    df_prev_local, qtd_dias_local = carregar_previsao_local(uf_sel)
    if df_prev_local is not None and qtd_dias_local >= 14:
        df_prev_cid = df_prev_local[df_prev_local["codigo_ibge"] == info_cidade["codigo_ibge"]].copy()
        if not df_prev_cid.empty:
            atualizado_em = df_prev_cid["atualizado_em"].iloc[0] if "atualizado_em" in df_prev_cid.columns else ""
            df_prev_cid = df_prev_cid.sort_values("data")
            df_prev_cid["data"] = pd.to_datetime(df_prev_cid["data"]).dt.strftime("%d/%m/%Y")
            tabela_prev = df_prev_cid[[
                "data", "temperature_2m_max", "temperature_2m_min",
                "precipitation_sum", "precipitation_probability_max", "wind_speed_10m_max"
            ]].copy()
            tabela_prev.columns = ["Data", "Máx (°C)", "Mín (°C)", "Chuva (mm)", "Chance Chuva (%)", "Vento Máx (km/h)"]
            if atualizado_em:
                st.caption(f"🤖 Previsão de 14 dias atualizada pelo robô em: **{atualizado_em}** (horário de Brasília)")
            st.dataframe(tabela_prev, use_container_width=True, hide_index=True, column_config=config_prev)
        else:
            st.info("Previsão não encontrada para este município no arquivo local.")
    else:
        try:
            df_prev = buscar_previsao_14dias(float(info_cidade["latitude"]), float(info_cidade["longitude"]))
            df_prev.columns = ["Data", "Máx (°C)", "Mín (°C)", "Chuva (mm)", "Chance Chuva (%)", "Vento Máx (km/h)"]
            st.caption("🌐 Previsão de 14 dias carregada ao vivo (Open-Meteo).")
            st.dataframe(df_prev, use_container_width=True, hide_index=True, column_config=config_prev)
        except Exception as erro:
            st.error(f"Não foi possível carregar a previsão ao vivo: {erro}")

with tab5:
    meses_mapa_disp = [0] + sorted(df_ano["mes"].unique())
    col_m1, col_m2 = st.columns([2, 1])
    with col_m1:
        mes_mapa = st.selectbox(
            "Período do mapa",
            meses_mapa_disp,
            index=0,
            format_func=lambda m: f"Acumulado Anual ({ano_sel})" if m == 0 else f"{MESES_PT[m]} de {ano_sel}",
            key="periodo_mapa_chuva",
        )
    with col_m2:
        st.write("")
        mostrar_distritos = st.checkbox("Mostrar distritos no mapa", value=True, key="chk_distritos_mapa")

    titulo_periodo = f"Ano {ano_sel}" if mes_mapa == 0 else f"{MESES_PT[mes_mapa]}/{ano_sel}"
    df_mapa = agregar_chuva_mapa(df_ano, municipios, modo_chuva, mes_mapa)
    df_muns = df_mapa[~df_mapa["eh_distrito"]].copy()
    df_dists = df_mapa[df_mapa["eh_distrito"]].copy()

    z_min = float(df_mapa["acumulado"].min()) if not df_mapa.empty else 0.0
    z_max = float(df_mapa["acumulado"].max()) if not df_mapa.empty else 1.0
    if z_max <= z_min:
        z_max = z_min + 1.0

    # Compatibilidade automática: Plotly 6.x (Choroplethmap/Scattermap) e 5.x (Choroplethmapbox/Scattermapbox)
    usa_map_novo = hasattr(go, "Choroplethmap")
    ChoroplethCls = go.Choroplethmap if usa_map_novo else go.Choroplethmapbox
    ScatterCls = go.Scattermap if usa_map_novo else go.Scattermapbox
    layout_mapa_key = "map" if usa_map_novo else "mapbox"

    try:
        geojson_uf = carregar_geojson_estado(cfg["codigo_uf"])

        fig_mapa = go.Figure()

        # Camada 1: polígonos oficiais dos municípios (estilo Jornal Nacional)
        fig_mapa.add_trace(ChoroplethCls(
            geojson=geojson_uf,
            locations=df_muns["cod_str"],
            featureidkey="properties.codarea",
            z=df_muns["acumulado"],
            zmin=z_min,
            zmax=z_max,
            colorscale=ESCALA_CHUVA_JN,
            marker=dict(
                opacity=0.82,
                line=dict(width=0.6, color="rgba(15, 23, 42, 0.7)"),
            ),
            colorbar=dict(
                title="Chuva (mm)",
                thickness=14,
                len=0.75,
                bgcolor="rgba(14, 17, 23, 0.65)",
            ),
            customdata=df_muns[["nome", "maior_diaria", "dias_chuva", "fonte"]].values,
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>"
                "Acumulado: <b>%{z:.1f} mm</b><br>"
                "Maior chuva diária: %{customdata[1]:.1f} mm<br>"
                "Dias com chuva (≥1 mm): %{customdata[2]}<br>"
                "Fonte: %{customdata[3]}"
                "<extra></extra>"
            ),
            name="Municípios",
        ))

        # Camada 2: distritos como pontos sobrepostos na mesma escala de cor
        if mostrar_distritos and not df_dists.empty:
            fig_mapa.add_trace(ScatterCls(
                lat=df_dists["latitude"],
                lon=df_dists["longitude"],
                mode="markers",
                marker=dict(
                    size=9,
                    color=df_dists["acumulado"],
                    colorscale=ESCALA_CHUVA_JN,
                    cmin=z_min,
                    cmax=z_max,
                    showscale=False,
                    opacity=0.95,
                ),
                customdata=df_dists[["nome", "acumulado", "maior_diaria", "dias_chuva", "fonte"]].values,
                hovertemplate=(
                    "<b>%{customdata[0]}</b> (Distrito)<br>"
                    "Acumulado: <b>%{customdata[1]:.1f} mm</b><br>"
                    "Maior chuva diária: %{customdata[2]:.1f} mm<br>"
                    "Dias com chuva (≥1 mm): %{customdata[3]}<br>"
                    "Fonte: %{customdata[4]}"
                    "<extra></extra>"
                ),
                name="Distritos",
            ))

        # Destaque sutil na localidade selecionada na barra lateral
        cod_sel_str = str(info_cidade["codigo_ibge"]).strip().split(".")[0]
        sel_row = df_mapa[df_mapa["cod_str"] == cod_sel_str]
        if not sel_row.empty:
            sr = sel_row.iloc[0]
            fig_mapa.add_trace(ScatterCls(
                lat=[float(sr["latitude"])],
                lon=[float(sr["longitude"])],
                mode="markers",
                marker=dict(size=14, color="#ffffff", opacity=0.9),
                hoverinfo="skip",
                showlegend=False,
            ))
            fig_mapa.add_trace(ScatterCls(
                lat=[float(sr["latitude"])],
                lon=[float(sr["longitude"])],
                mode="markers",
                marker=dict(size=8, color="#0e1117", opacity=1.0),
                customdata=[[sr["nome"], sr["tipo"], sr["acumulado"]]],
                hovertemplate="<b>📍 %{customdata[0]}</b> (%{customdata[1]})<br>Acumulado: <b>%{customdata[2]:.1f} mm</b><extra></extra>",
                showlegend=False,
            ))

        fig_mapa.update_layout(
            title=f"Mapa de Chuva Acumulada — {cfg['nome']} ({titulo_periodo}) · {modo_chuva}",
            **{
                layout_mapa_key: dict(
                    style="carto-darkmatter",
                    center=cfg["center"],
                    zoom=cfg["zoom"],
                )
            },
            template="plotly_dark",
            paper_bgcolor="#0e1117",
            height=600,
            margin=dict(l=0, r=0, t=48, b=0),
            showlegend=False,
        )
        st.plotly_chart(fig_mapa, use_container_width=True)
        st.caption(
            "💡 Use o scroll do mouse (ou pinça no celular) para dar zoom em qualquer cidade ou distrito. "
            "O marcador branco indica a localidade selecionada na barra lateral."
        )

        # Ranking Top 5 mais chuvosos e Top 5 mais secos
        col_top1, col_top2 = st.columns(2)
        with col_top1:
            st.markdown(f"**⛈️ Top 5 mais chuvosos ({titulo_periodo})**")
            top_mais = df_mapa.sort_values("acumulado", ascending=False).head(5)[["nome", "tipo", "acumulado", "maior_diaria"]].copy()
            top_mais.columns = ["Localidade", "Tipo", "Acumulado (mm)", "Máx Diária (mm)"]
            st.dataframe(
                top_mais,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Acumulado (mm)": st.column_config.NumberColumn(format="%.1f"),
                    "Máx Diária (mm)": st.column_config.NumberColumn(format="%.1f"),
                },
            )
        with col_top2:
            st.markdown(f"**☀️ Top 5 mais secos ({titulo_periodo})**")
            top_menos = df_mapa.sort_values("acumulado", ascending=True).head(5)[["nome", "tipo", "acumulado", "maior_diaria"]].copy()
            top_menos.columns = ["Localidade", "Tipo", "Acumulado (mm)", "Máx Diária (mm)"]
            st.dataframe(
                top_menos,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Acumulado (mm)": st.column_config.NumberColumn(format="%.1f"),
                    "Máx Diária (mm)": st.column_config.NumberColumn(format="%.1f"),
                },
            )
    except Exception as erro:
        st.warning(f"Não foi possível carregar a malha de municípios do IBGE agora: {erro}")

st.divider()

meses_presentes = sorted(df_cid["mes"].unique())
mes_sel = st.selectbox(
    "Escolha o mês para visualizar os dias:",
    meses_presentes,
    index=len(meses_presentes) - 1,
    format_func=lambda m: MESES_PT[m],
)

df_mes = df_cid[df_cid["mes"] == mes_sel].copy()
nome_mes = MESES_PT[mes_sel]

st.markdown(
    f'<div class="month-banner">🌧️ Total de Chuva em {nome_mes} ({fonte_chuva}): <strong>{df_mes["chuva_ativa"].sum():.1f} mm</strong></div>',
    unsafe_allow_html=True,
)
st.markdown(
    f'<div class="month-banner">🌡️ Máxima no Mês: <strong>{df_mes["temperature_2m_max"].max():.1f} °C</strong></div>',
    unsafe_allow_html=True,
)
st.markdown(
    f'<div class="month-banner">❄️ Mínima no Mês: <strong>{df_mes["temperature_2m_min"].min():.1f} °C</strong></div>',
    unsafe_allow_html=True,
)

tabela = df_mes[[
    "data", "temperature_2m_max", "temperature_2m_min",
    "chuva_ativa", "temperature_2m_mean", "wind_speed_10m_max"
]].copy()
tabela["data"] = tabela["data"].dt.strftime("%d/%m/%Y")
tabela.columns = ["Data", "Temp. Máx (°C)", "Temp. Mín (°C)", "Chuva (mm)", "Temp. Média (°C)", "Vento Máx (km/h)"]

config_mes = {
    "Temp. Máx (°C)": st.column_config.NumberColumn(format="%.1f"),
    "Temp. Mín (°C)": st.column_config.NumberColumn(format="%.1f"),
    "Chuva (mm)": st.column_config.NumberColumn(format="%.1f"),
    "Temp. Média (°C)": st.column_config.NumberColumn(format="%.1f"),
    "Vento Máx (km/h)": st.column_config.NumberColumn(format="%.1f"),
}
st.dataframe(tabela, use_container_width=True, hide_index=True, column_config=config_mes)