import csv
import gzip
import time
from datetime import date, timedelta
from pathlib import Path
import requests

BASE_DIR = Path(__file__).resolve().parent.parent
PASTA_HISTORICO = BASE_DIR / "dados" / "to" / "historico"
URL_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"

DISTRITOS = [
    {
        "codigo_ibge": "172100010",
        "municipio": "Buritirana (Palmas)",
        "latitude": -10.25333,
        "longitude": -47.88746,
    },
    {
        "codigo_ibge": "172100015",
        "municipio": "Taquaruçu (Palmas)",
        "latitude": -10.31404,
        "longitude": -48.15973,
    },
]

CODIGOS_DISTRITOS = {d["codigo_ibge"] for d in DISTRITOS}


def requisitar_distritos(start_date: str, end_date: str, variaveis_diarias):
    params = {
        "latitude": ",".join(f"{d['latitude']:.5f}" for d in DISTRITOS),
        "longitude": ",".join(f"{d['longitude']:.5f}" for d in DISTRITOS),
        "start_date": start_date,
        "end_date": end_date,
        "daily": ",".join(variaveis_diarias),
        "models": "era5_seamless",
        "timezone": "America/Sao_Paulo",
    }
    for tentativa in range(1, 6):
        try:
            resp = requests.get(URL_ARCHIVE, params=params, timeout=45)
            if resp.status_code == 429:
                espera = 15 * tentativa
                print(f"  [429] Aguardando {espera}s...")
                time.sleep(espera)
                continue
            resp.raise_for_status()
            dados = resp.json()
            return dados if isinstance(dados, list) else [dados]
        except Exception as e:
            espera = 5 * tentativa
            print(f"  [Erro] {e}. Tentando em {espera}s ({tentativa}/5)...")
            time.sleep(espera)
    raise RuntimeError(f"Falha ao baixar {start_date}..{end_date}")


def processar_arquivo(caminho: Path):
    nome = caminho.name
    ano_str = nome.replace("clima_tocantins_", "").replace(".csv.gz", "")
    if not ano_str.isdigit():
        return
    ano = int(ano_str)

    # Lê o arquivo existente e identifica quais distritos já estão presentes
    with gzip.open(caminho, mode="rt", encoding="utf-8", newline="") as f:
        leitor = csv.reader(f)
        cabecalho = next(leitor)
        linhas_existentes = list(leitor)

    presentes = {linha[0] for linha in linhas_existentes if linha}
    faltantes = [d for d in DISTRITOS if d["codigo_ibge"] not in presentes]

    if not faltantes:
        print(f"[TO {ano}] Os 2 distritos já estão no arquivo. Pulando...")
        return

    variaveis_diarias = [c for c in cabecalho if c not in ("codigo_ibge", "municipio", "data", "time")]
    ontem = date.today() - timedelta(days=1)
    inicio = date(ano, 1, 1)
    fim = min(date(ano, 12, 31), ontem)

    print(f"[TO {ano}] Baixando Buritirana + Taquaruçu ({inicio} -> {fim})...")
    respostas = requisitar_distritos(inicio.isoformat(), fim.isoformat(), variaveis_diarias)

    novas_linhas = []
    for dist, item in zip(DISTRITOS, respostas):
        if dist["codigo_ibge"] in presentes:
            continue
        daily = item.get("daily", {})
        datas = daily.get("time", [])
        for idx, data_str in enumerate(datas):
            linha = []
            for col in cabecalho:
                if col == "codigo_ibge":
                    linha.append(dist["codigo_ibge"])
                elif col == "municipio":
                    linha.append(dist["municipio"])
                elif col in ("data", "time"):
                    linha.append(data_str)
                else:
                    lst = daily.get(col, [])
                    val = lst[idx] if idx < len(lst) else None
                    linha.append("" if val is None else f"{float(val):.2f}")
            novas_linhas.append(linha)

    arquivo_tmp = caminho.with_suffix(".gz.tmp")
    with gzip.open(arquivo_tmp, mode="wt", encoding="utf-8", newline="") as f:
        escritor = csv.writer(f)
        escritor.writerow(cabecalho)
        escritor.writerows(linhas_existentes)
        escritor.writerows(novas_linhas)
    arquivo_tmp.replace(caminho)
    print(f"[TO {ano}] OK! +{len(novas_linhas)} linhas adicionadas.")
    time.sleep(1.0)


def main():
    arquivos = sorted(PASTA_HISTORICO.glob("clima_tocantins_*.csv.gz"), reverse=True)
    if not arquivos:
        print("Nenhum arquivo encontrado em dados/to/historico/")
        return

    print(f"Encontrados {len(arquivos)} arquivos do Tocantins (ordem decrescente).")
    for arq in arquivos:
        processar_arquivo(arq)

    print("\nPronto! Buritirana (Palmas) e Taquaruçu (Palmas) adicionados em todos os anos já baixados.")


if __name__ == "__main__":
    main()