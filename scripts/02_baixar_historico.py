import csv
import gzip
import sys
import time
from datetime import date, timedelta
from pathlib import Path
import requests

BASE_DIR = Path(__file__).resolve().parent.parent
URL_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"

ANO_INICIAL = 2026
ANO_FINAL = 2000
TAMANHO_LOTE = 20
PAUSA_ENTRE_LOTES = 4.0
PAUSA_ENTRE_ANOS = 2.0
MAX_TENTATIVAS = 6

NOMES_ESTADOS = {
    "ac": "acre",
    "al": "alagoas",
    "ap": "amapa",
    "am": "amazonas",
    "ba": "bahia",
    "ce": "ceara",
    "df": "distrito_federal",
    "es": "espirito_santo",
    "go": "goias",
    "ma": "maranhao",
    "mt": "mato_grosso",
    "ms": "mato_grosso_do_sul",
    "mg": "minas_gerais",
    "pa": "para",
    "pb": "paraiba",
    "pr": "parana",
    "pe": "pernambuco",
    "pi": "piaui",
    "rj": "rio_de_janeiro",
    "rn": "rio_grande_do_norte",
    "rs": "rio_grande_do_sul",
    "ro": "rondonia",
    "rr": "roraima",
    "sc": "santa_catarina",
    "sp": "sao_paulo",
    "se": "sergipe",
    "to": "tocantins",
}

VARIAVEIS_DIARIAS = [
    "temperature_2m_max",
    "temperature_2m_min",
    "temperature_2m_mean",
    "precipitation_sum",
    "rain_sum",
    "wind_speed_10m_max",
    "wind_gusts_10m_max",
    "wind_direction_10m_dominant",
    "shortwave_radiation_sum",
    "et0_fao_evapotranspiration",
]

COLUNAS_SAIDA = ["codigo_ibge", "municipio", "data"] + VARIAVEIS_DIARIAS


def carregar_municipios(arquivo_csv: Path):
    municipios = []
    with open(arquivo_csv, mode="r", encoding="utf-8") as f:
        leitor = csv.DictReader(f)
        for linha in leitor:
            municipios.append(
                {
                    "codigo_ibge": linha["codigo_ibge"].strip(),
                    "municipio": linha["municipio"].strip(),
                    "latitude": float(linha["latitude"]),
                    "longitude": float(linha["longitude"]),
                }
            )
    return municipios


def requisitar_lote(lote, start_date: str, end_date: str):
    params = {
        "latitude": ",".join(f"{m['latitude']:.5f}" for m in lote),
        "longitude": ",".join(f"{m['longitude']:.5f}" for m in lote),
        "start_date": start_date,
        "end_date": end_date,
        "daily": ",".join(VARIAVEIS_DIARIAS),
        "models": "era5_seamless",
        "timezone": "America/Sao_Paulo",
    }

    for tentativa in range(1, MAX_TENTATIVAS + 1):
        try:
            resp = requests.get(URL_ARCHIVE, params=params, timeout=60)
            if resp.status_code == 429:
                espera = 20 * tentativa
                print(f"    [429] Limite da API. Aguardando {espera}s (tentativa {tentativa}/{MAX_TENTATIVAS})...")
                time.sleep(espera)
                continue
            resp.raise_for_status()
            dados = resp.json()
            return dados if isinstance(dados, list) else [dados]
        except Exception as e:
            espera = 5 * tentativa
            print(f"    [Erro] {e}. Tentando novamente em {espera}s ({tentativa}/{MAX_TENTATIVAS})...")
            time.sleep(espera)

    raise RuntimeError(f"Falha após {MAX_TENTATIVAS} tentativas para lote em {start_date}..{end_date}")


def baixar_ano(sigla: str, nome_estado: str, municipios, ano: int, pasta_historico: Path):
    arquivo_saida = pasta_historico / f"clima_{nome_estado}_{ano}.csv.gz"
    if arquivo_saida.exists() and arquivo_saida.stat().st_size > 0:
        print(f"[{sigla.upper()} {ano}] Já existe ({arquivo_saida.name}). Pulando...")
        return

    ontem = date.today() - timedelta(days=1)
    inicio = date(ano, 1, 1)
    fim = min(date(ano, 12, 31), ontem)

    if inicio > fim:
        print(f"[{sigla.upper()} {ano}] Ano ainda no futuro. Pulando...")
        return

    start_str = inicio.isoformat()
    end_str = fim.isoformat()
    total_mun = len(municipios)
    total_lotes = (total_mun + TAMANHO_LOTE - 1) // TAMANHO_LOTE

    pasta_tmp = pasta_historico / "tmp"
    pasta_tmp.mkdir(parents=True, exist_ok=True)

    print(f"\n[{sigla.upper()} {ano}] Baixando {start_str} até {end_str} ({total_mun} municípios)...")

    arquivos_lotes = []
    for idx_lote in range(total_lotes):
        lote_num = idx_lote + 1
        i = idx_lote * TAMANHO_LOTE
        lote = municipios[i : i + TAMANHO_LOTE]
        arq_lote = pasta_tmp / f"{ano}_lote_{lote_num:02d}.csv.gz"
        arquivos_lotes.append(arq_lote)

        # Checkpoint: se esse lote já foi salvo antes, pula sem gastar API!
        if arq_lote.exists() and arq_lote.stat().st_size > 0:
            print(f"  Lote {lote_num}/{total_lotes} já salvo. Pulando...")
            continue

        print(f"  Lote {lote_num}/{total_lotes} ({len(lote)} municípios)...")
        respostas = requisitar_lote(lote, start_str, end_str)

        arq_lote_tmp = arq_lote.with_suffix(".gz.tmp")
        linhas_lote = 0
        try:
            with gzip.open(arq_lote_tmp, mode="wt", newline="", encoding="utf-8") as f:
                escritor = csv.writer(f)
                escritor.writerow(COLUNAS_SAIDA)

                for mun, item in zip(lote, respostas):
                    daily = item.get("daily", {})
                    datas = daily.get("time", [])
                    listas_vars = [daily.get(v, []) for v in VARIAVEIS_DIARIAS]

                    for idx, data_str in enumerate(datas):
                        valores = [
                            lst[idx] if idx < len(lst) and lst[idx] is not None else ""
                            for lst in listas_vars
                        ]
                        escritor.writerow([mun["codigo_ibge"], mun["municipio"], data_str] + valores)
                        linhas_lote += 1

            arq_lote_tmp.replace(arq_lote)
            print(f"    -> Lote {lote_num}/{total_lotes} salvo ({linhas_lote:,} linhas).")
        except Exception:
            if arq_lote_tmp.exists():
                arq_lote_tmp.unlink()
            raise

        if lote_num < total_lotes:
            time.sleep(PAUSA_ENTRE_LOTES)

    # Todos os lotes concluídos: junta tudo no arquivo final do ano
    arquivo_tmp = arquivo_saida.with_suffix(".gz.tmp")
    linhas_salvas = 0
    with gzip.open(arquivo_tmp, mode="wt", newline="", encoding="utf-8") as f_out:
        escritor = csv.writer(f_out)
        escritor.writerow(COLUNAS_SAIDA)

        for arq_lote in arquivos_lotes:
            with gzip.open(arq_lote, mode="rt", encoding="utf-8", newline="") as f_in:
                leitor = csv.reader(f_in)
                next(leitor, None)  # pula cabeçalho do lote
                for linha in leitor:
                    escritor.writerow(linha)
                    linhas_salvas += 1

    arquivo_tmp.replace(arquivo_saida)

    # Remove os lotes temporários daquele ano após consolidar
    for arq_lote in arquivos_lotes:
        if arq_lote.exists():
            arq_lote.unlink()

    tamanho_kb = arquivo_saida.stat().st_size / 1024
    print(f"[{sigla.upper()} {ano}] OK! {linhas_salvas:,} linhas salvas em {arquivo_saida.name} ({tamanho_kb:.1f} KB)")


def main():
    sigla = (sys.argv[1] if len(sys.argv) > 1 else "TO").lower().strip()
    if sigla not in NOMES_ESTADOS:
        print(f"Sigla inválida: '{sigla}'. Use ex: TO, GO, SP.")
        sys.exit(1)

    nome_estado = NOMES_ESTADOS[sigla]
    pasta_estado = BASE_DIR / "dados" / sigla
    arquivo_mun = pasta_estado / f"municipios_{nome_estado}.csv"
    pasta_historico = pasta_estado / "historico"

    if not arquivo_mun.exists():
        print(f"Arquivo não encontrado: {arquivo_mun}")
        print(f"Rode primeiro: python scripts\\01_baixar_municipios.py {sigla.upper()}")
        sys.exit(1)

    pasta_historico.mkdir(parents=True, exist_ok=True)
    municipios = carregar_municipios(arquivo_mun)
    print(f"=== ClimaTech Brasil | {sigla.upper()} ({len(municipios)} municípios) | {ANO_INICIAL} -> {ANO_FINAL} ===")

    for ano in range(ANO_INICIAL, ANO_FINAL - 1, -1):
        baixar_ano(sigla, nome_estado, municipios, ano, pasta_historico)
        if ano > ANO_FINAL:
            time.sleep(PAUSA_ENTRE_ANOS)

    print(f"\nConcluído! Todos os arquivos de {sigla.upper()} estão em: {pasta_historico}")


if __name__ == "__main__":
    main()