import csv
import gzip
import os
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np
import requests
import xarray as xr

# --- CONFIGURAÇÕES MULTI-ESTADO ---
# Para adicionar um novo estado no futuro (ex: SP, DF, MT), basta incluir aqui:
ESTADOS = {
    "go": {"nome": "Goiás", "prefixo": "goias"},
    "to": {"nome": "Tocantins", "prefixo": "tocantins"},
}

CHUNK_SIZE = 50
DIAS_PASSADOS = 14
DIAS_PREVISAO = 14

URL_FORECAST = "https://api.open-meteo.com/v1/forecast"
URL_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"

VARIAVEIS_HISTORICO = [
    "temperature_2m_max",
    "temperature_2m_min",
    "temperature_2m_mean",
    "apparent_temperature_max",
    "apparent_temperature_min",
    "precipitation_sum",
    "rain_sum",
    "precipitation_hours",
    "wind_speed_10m_max",
    "shortwave_radiation_sum",
]

VARIAVEIS_FORECAST = VARIAVEIS_HISTORICO + ["precipitation_probability_max"]

COLUNAS_HISTORICO = ["codigo_ibge", "municipio", "data"] + VARIAVEIS_HISTORICO
COLUNAS_PREVISAO = [
    "codigo_ibge", "municipio", "data",
    "temperature_2m_max", "temperature_2m_min",
    "precipitation_sum", "precipitation_probability_max",
    "wind_speed_10m_max", "atualizado_em",
]
COLUNAS_ATUAL = [
    "codigo_ibge", "municipio", "temperature_2m", "apparent_temperature",
    "relative_humidity_2m", "precipitation", "precipitation_probability",
    "weather_code", "wind_speed_10m", "atualizado_em",
]


def caminhos_estado(uf: str):
    prefixo = ESTADOS[uf]["prefixo"]
    base = f"dados/{uf}"
    return {
        "municipios": f"{base}/municipios_{prefixo}.csv",
        "historico": f"{base}/historico",
        "previsao": f"{base}/previsao_14dias.csv",
        "atual": f"{base}/clima_atual.csv",
        "prefixo": prefixo,
    }


def carregar_municipios(caminho_csv: str, uf: str):
    municipios = []
    with open(caminho_csv, mode="r", encoding="utf-8") as f:
        for linha in csv.DictReader(f):
            nome = (linha.get("nome") or linha.get("municipio") or "").strip()
            municipios.append({
                "uf": uf,
                "codigo_ibge": linha["codigo_ibge"].strip(),
                "nome": nome,
                "latitude": float(linha["latitude"]),
                "longitude": float(linha["longitude"]),
            })
    return municipios


def previsao_tem_todos_municipios(caminho_previsao: str, codigos_esperados: set) -> bool:
    """Retorna False se o arquivo não existir ou se faltar algum município/distrito novo."""
    if not os.path.exists(caminho_previsao):
        return False
    presentes = set()
    with open(caminho_previsao, mode="r", encoding="utf-8") as f:
        for linha in csv.DictReader(f):
            cod = (linha.get("codigo_ibge") or "").strip()
            if cod:
                presentes.add(cod)
    return codigos_esperados.issubset(presentes)


def dividir_em_lotes(lista, tamanho):
    for i in range(0, len(lista), tamanho):
        yield lista[i : i + tamanho]


def formatar_valor(val):
    if val is None:
        return ""
    return f"{float(val):.2f}"


def requisitar_json(url, params, tentativas=4, timeout=45):
    for tentativa in range(1, tentativas + 1):
        try:
            resp = requests.get(url, params=params, timeout=timeout)
            if resp.status_code == 429:
                espera = 15 * tentativa
                print(f"    [429] Aguardando {espera}s...", flush=True)
                time.sleep(espera)
                continue
            resp.raise_for_status()
            dados = resp.json()
            return [dados] if isinstance(dados, dict) else dados
        except requests.exceptions.RequestException as erro:
            if tentativa == tentativas:
                raise
            espera = 5 * tentativa
            print(f"    [Tentativa {tentativa}/{tentativas}] Oscilação ({erro}). Retentando em {espera}s...", flush=True)
            time.sleep(espera)


def atualizar_clima_atual(uf: str, municipios, caminho_saida: str, agora_br_str: str):
    linhas = []
    lotes = list(dividir_em_lotes(municipios, CHUNK_SIZE))
    for i, lote in enumerate(lotes, start=1):
        print(f"  [{uf.upper()} Tempo Agora] Lote {i}/{len(lotes)}...", flush=True)
        params = {
            "latitude": ",".join(str(m["latitude"]) for m in lote),
            "longitude": ",".join(str(m["longitude"]) for m in lote),
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m",
            "hourly": "precipitation_probability",
            "forecast_hours": 1,
            "timezone": "America/Sao_Paulo",
        }
        dados_lote = requisitar_json(URL_FORECAST, params)
        for mun, item in zip(lote, dados_lote):
            cur = item.get("current", {})
            prob = ""
            hourly = item.get("hourly", {})
            if hourly.get("precipitation_probability"):
                val_p = hourly["precipitation_probability"][0]
                prob = "" if val_p is None else f"{float(val_p):.0f}"

            linhas.append([
                mun["codigo_ibge"],
                mun["nome"],
                formatar_valor(cur.get("temperature_2m")),
                formatar_valor(cur.get("apparent_temperature")),
                formatar_valor(cur.get("relative_humidity_2m")),
                formatar_valor(cur.get("precipitation")),
                prob,
                cur.get("weather_code", ""),
                formatar_valor(cur.get("wind_speed_10m")),
                agora_br_str,
            ])
        time.sleep(1.0)

    os.makedirs(os.path.dirname(caminho_saida), exist_ok=True)
    with open(caminho_saida, mode="w", encoding="utf-8", newline="") as f:
        escritor = csv.writer(f)
        escritor.writerow(COLUNAS_ATUAL)
        escritor.writerows(linhas)
    print(f"[{uf.upper()} TEMPO AGORA SALVO] {caminho_saida} -> {len(linhas)} cidades", flush=True)


def buscar_forecast_e_passado_recente(uf: str, municipios, caminho_previsao: str, hoje: date, agora_br_str: str):
    linhas_previsao = []
    provisorio = {}
    lotes = list(dividir_em_lotes(municipios, CHUNK_SIZE))
    for i, lote in enumerate(lotes, start=1):
        print(f"  [{uf.upper()} Forecast 14d] Lote {i}/{len(lotes)}...", flush=True)
        params = {
            "latitude": ",".join(str(m["latitude"]) for m in lote),
            "longitude": ",".join(str(m["longitude"]) for m in lote),
            "daily": ",".join(VARIAVEIS_FORECAST),
            "past_days": DIAS_PASSADOS,
            "forecast_days": DIAS_PREVISAO,
            "timezone": "America/Sao_Paulo",
        }
        dados_lote = requisitar_json(URL_FORECAST, params)
        for mun, item in zip(lote, dados_lote):
            daily = item["daily"]
            for idx, data_str in enumerate(daily["time"]):
                data_obj = date.fromisoformat(data_str)
                if data_obj >= hoje:
                    linhas_previsao.append([
                        mun["codigo_ibge"], mun["nome"], data_str,
                        formatar_valor(daily["temperature_2m_max"][idx]),
                        formatar_valor(daily["temperature_2m_min"][idx]),
                        formatar_valor(daily["precipitation_sum"][idx]),
                        formatar_valor(daily["precipitation_probability_max"][idx]),
                        formatar_valor(daily["wind_speed_10m_max"][idx]),
                        agora_br_str,
                    ])
                if data_obj <= hoje:
                    valores = [formatar_valor(daily[v][idx]) for v in VARIAVEIS_HISTORICO]
                    if valores[0] != "":
                        provisorio[(mun["codigo_ibge"], data_str)] = valores
        time.sleep(1.5)

    os.makedirs(os.path.dirname(caminho_previsao), exist_ok=True)
    with open(caminho_previsao, mode="w", encoding="utf-8", newline="") as f:
        escritor = csv.writer(f)
        escritor.writerow(COLUNAS_PREVISAO)
        escritor.writerows(linhas_previsao)
    print(f"[{uf.upper()} PREVISÃO 14d SALVA] {caminho_previsao} -> {len(linhas_previsao)} linhas", flush=True)
    return provisorio


def buscar_oficial_recente(uf: str, municipios, inicio_janela: date, fim_oficial: date):
    oficial = {}
    lotes = list(dividir_em_lotes(municipios, CHUNK_SIZE))
    for i, lote in enumerate(lotes, start=1):
        print(f"  [{uf.upper()} Oficial ERA5] Lote {i}/{len(lotes)}...", flush=True)
        params = {
            "latitude": ",".join(str(m["latitude"]) for m in lote),
            "longitude": ",".join(str(m["longitude"]) for m in lote),
            "start_date": inicio_janela.strftime("%Y-%m-%d"),
            "end_date": fim_oficial.strftime("%Y-%m-%d"),
            "daily": ",".join(VARIAVEIS_HISTORICO),
            "models": "era5_seamless",
            "timezone": "America/Sao_Paulo",
        }
        dados_lote = requisitar_json(URL_ARCHIVE, params)
        for mun, item in zip(lote, dados_lote):
            daily = item["daily"]
            for idx, data_str in enumerate(daily["time"]):
                if daily["temperature_2m_max"][idx] is not None:
                    valores = [formatar_valor(daily[v][idx]) for v in VARIAVEIS_HISTORICO]
                    oficial[(mun["codigo_ibge"], data_str)] = valores
        time.sleep(1.5)
    return oficial


def buscar_merge_recente_todos(todos_municipios, inicio_janela: date, hoje: date):
    """Baixa cada .grib2 do CPTEC/INPE MERGE apenas 1 vez e extrai para todos os estados."""
    chuva_merge = {}
    chaves_cid = [(m["uf"], m["codigo_ibge"]) for m in todos_municipios]
    lats = np.array([m["latitude"] for m in todos_municipios], dtype=float)
    lons_orig = np.array([m["longitude"] for m in todos_municipios], dtype=float)
    lats_da = xr.DataArray(lats, dims="cidade")
    dias_ok = 0

    d = inicio_janela
    while d <= hoje:
        nome_arq = f"MERGE_CPTEC_{d.strftime('%Y%m%d')}.grib2"
        url = f"https://ftp.cptec.inpe.br/modelos/tempo/MERGE/GPM/DAILY/{d.year}/{d.month:02d}/{nome_arq}"
        caminho_tmp = f"/tmp/{nome_arq}"
        try:
            r = requests.get(url, timeout=25)
            if r.status_code == 200:
                with open(caminho_tmp, "wb") as f:
                    f.write(r.content)
                ds = xr.open_dataset(caminho_tmp, engine="cfgrib", backend_kwargs={"indexpath": ""})
                var_nome = list(ds.data_vars)[0]
                lons_busca = lons_orig + 360.0 if float(ds.longitude.max()) > 180 else lons_orig
                lons_da = xr.DataArray(lons_busca, dims="cidade")
                vals = ds[var_nome].sel(latitude=lats_da, longitude=lons_da, method="nearest").values
                ds.close()
                os.remove(caminho_tmp)
                data_str = d.strftime("%Y-%m-%d")
                for (uf, cod), val in zip(chaves_cid, vals):
                    v = 0.0 if (np.isnan(val) or val < 0) else float(val)
                    chuva_merge[(uf, cod, data_str)] = f"{v:.2f}"
                dias_ok += 1
        except Exception as e:
            if os.path.exists(caminho_tmp):
                os.remove(caminho_tmp)
            print(f"  [MERGE] {d} indisponível ({e})", flush=True)
        d += timedelta(days=1)

    print(f"[MERGE/INPE] {dias_ok} dias recentes obtidos para todos os estados.", flush=True)
    return chuva_merge


def atualizar_arquivo_ano(uf: str, prefixo: str, pasta_historico: str, ano: int, municipios_map, provisorio, oficial, chuva_merge):
    os.makedirs(pasta_historico, exist_ok=True)
    caminho = os.path.join(pasta_historico, f"clima_{prefixo}_{ano}.csv.gz")
    registros = {}
    idx_chuva = VARIAVEIS_HISTORICO.index("precipitation_sum")

    if os.path.exists(caminho):
        with gzip.open(caminho, mode="rt", encoding="utf-8", newline="") as gz:
            for row in csv.DictReader(gz):
                cod = row["codigo_ibge"]
                data_str = (row.get("data") or row.get("time") or "")[:10]
                registros[(cod, data_str)] = [row.get(v, "") for v in VARIAVEIS_HISTORICO]

    chuva_anterior = {k: v[idx_chuva] for k, v in registros.items()}

    # 1) Preenche dias faltantes/recentes com previsão (past_days)
    for (cod, data_str), valores in provisorio.items():
        if data_str.startswith(f"{ano}-") and (cod, data_str) not in oficial:
            registros[(cod, data_str)] = list(valores)

    # 2) Quando o ERA5 oficial fecha, sobrescreve corrigindo
    for (cod, data_str), valores in oficial.items():
        if data_str.startswith(f"{ano}-"):
            registros[(cod, data_str)] = list(valores)

    # 3) Aplica precipitação calibrada do CPTEC/INPE MERGE quando disponível
    for key in list(registros.keys()):
        cod, data_str = key
        chave_merge = (uf, cod, data_str)
        if chave_merge in chuva_merge:
            registros[key][idx_chuva] = chuva_merge[chave_merge]
        elif key in chuva_anterior and key in oficial and chuva_anterior[key] != "":
            registros[key][idx_chuva] = chuva_anterior[key]

    chaves_ordenadas = sorted(registros.keys(), key=lambda x: (x[0], x[1]))
    with gzip.open(caminho, mode="wt", encoding="utf-8", newline="") as gz:
        escritor = csv.writer(gz)
        escritor.writerow(COLUNAS_HISTORICO)
        for cod, data_str in chaves_ordenadas:
            escritor.writerow([cod, municipios_map[cod], data_str] + registros[(cod, data_str)])
    print(f"[{uf.upper()} HISTÓRICO ATUALIZADO] {caminho} -> {len(chaves_ordenadas)} linhas", flush=True)


def main():
    fuso_br = timezone(timedelta(hours=-3))
    agora_br = datetime.now(fuso_br)
    agora_br_str = agora_br.strftime("%d/%m/%Y %H:%M")
    hoje = agora_br.date()

    dados_estados = {}
    todos_municipios = []
    falta_previsao_ou_cidade = False

    for uf in ESTADOS:
        paths = caminhos_estado(uf)
        if not os.path.exists(paths["municipios"]):
            print(f"[PULANDO {uf.upper()}] Arquivo não encontrado: {paths['municipios']}", flush=True)
            continue
        muns = carregar_municipios(paths["municipios"], uf)
        codigos_esperados = {m["codigo_ibge"] for m in muns}
        dados_estados[uf] = {
            "paths": paths,
            "municipios": muns,
            "map": {m["codigo_ibge"]: m["nome"] for m in muns},
        }
        todos_municipios.extend(muns)
        if not previsao_tem_todos_municipios(paths["previsao"], codigos_esperados):
            print(f"[{uf.upper()}] Falta previsão ou entraram municípios/distritos novos -> forçando modo completo!", flush=True)
            falta_previsao_ou_cidade = True

    # Sempre atualiza o Tempo Agora de todos os estados (roda de 1 em 1h)
    for uf, info in dados_estados.items():
        atualizar_clima_atual(uf, info["municipios"], info["paths"]["atual"], agora_br_str)

    # Modo completo às 00h, 06h, 12h e 18h BRT, ou se faltar previsão/distrito novo
    rodar_completo = (agora_br.hour in {0, 6, 12, 18}) or falta_previsao_ou_cidade
    if not rodar_completo:
        print(f"[MODO RÁPIDO] Hora {agora_br.hour:02d}h BRT: apenas Tempo Agora atualizado.", flush=True)
        return

    inicio_janela = hoje - timedelta(days=DIAS_PASSADOS)
    fim_oficial = hoje - timedelta(days=2)

    chuva_merge = buscar_merge_recente_todos(todos_municipios, inicio_janela, hoje)

    for uf, info in dados_estados.items():
        print(f"\n=== Atualização completa: {uf.upper()} ===", flush=True)
        provisorio = buscar_forecast_e_passado_recente(
            uf, info["municipios"], info["paths"]["previsao"], hoje, agora_br_str
        )
        oficial = buscar_oficial_recente(uf, info["municipios"], inicio_janela, fim_oficial)

        for ano in sorted({inicio_janela.year, hoje.year}):
            atualizar_arquivo_ano(
                uf,
                info["paths"]["prefixo"],
                info["paths"]["historico"],
                ano,
                info["map"],
                provisorio,
                oficial,
                chuva_merge,
            )


if __name__ == "__main__":
    main()