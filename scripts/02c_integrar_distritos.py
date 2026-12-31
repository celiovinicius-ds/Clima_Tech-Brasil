import csv
import gzip
import sys
import time
from datetime import date, timedelta
from pathlib import Path
import requests

BASE_DIR = Path(__file__).resolve().parent.parent
URL_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"

ESTADOS = {
    "go": {"prefixo": "goias", "codigo_uf": "52", "uf": "GO"},
    "to": {"prefixo": "tocantins", "codigo_uf": "17", "uf": "TO"},
}

COLUNAS_ID = ("codigo_ibge", "municipio", "nome_municipio", "nome", "data", "time")

TAMANHO_LOTE = 35
PAUSA_ENTRE_LOTES = 2.0
MAX_TENTATIVAS = 6


def carregar_candidatos(arq_cand: Path):
    if not arq_cand.exists():
        print(f"[ERRO] Não encontrado: {arq_cand}")
        return []
    with open(arq_cand, mode="r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def integrar_no_csv_municipios(arq_mun: Path, candidatos, cfg: dict):
    with open(arq_mun, mode="r", encoding="utf-8") as f:
        leitor = csv.DictReader(f)
        cabecalho = leitor.fieldnames
        existentes = list(leitor)

    col_nome = "nome" if "nome" in cabecalho else "municipio"
    codigos_exist = {r["codigo_ibge"].strip() for r in existentes}
    nomes_exist = {r[col_nome].strip().lower() for r in existentes}

    adicionados = []
    for c in candidatos:
        cod = c["codigo_ibge"].strip()
        nome = c["nome"].strip()
        if cod in codigos_exist or nome.lower() in nomes_exist:
            continue

        nova = {}
        for col in cabecalho:
            if col == "codigo_ibge":
                nova[col] = cod
            elif col in ("nome", "municipio"):
                nova[col] = nome
            elif col == "latitude":
                nova[col] = c["latitude"].strip()
            elif col == "longitude":
                nova[col] = c["longitude"].strip()
            elif col == "codigo_uf":
                nova[col] = cfg["codigo_uf"]
            elif col == "uf":
                nova[col] = cfg["uf"]
            elif col == "capital":
                nova[col] = "0"
            else:
                nova[col] = ""
        existentes.append(nova)
        codigos_exist.add(cod)
        nomes_exist.add(nome.lower())
        adicionados.append({
            "codigo_ibge": cod,
            "nome": nome,
            "latitude": float(c["latitude"]),
            "longitude": float(c["longitude"]),
        })

    if adicionados:
        with open(arq_mun, mode="w", newline="", encoding="utf-8") as f:
            escritor = csv.DictWriter(f, fieldnames=cabecalho)
            escritor.writeheader()
            escritor.writerows(existentes)
        print(f"[CSV] +{len(adicionados)} novos distritos adicionados em {arq_mun.name} (total: {len(existentes)}).")
    else:
        print(f"[CSV] Nenhum distrito novo para adicionar em {arq_mun.name}.")

    todos_distritos = []
    for r in existentes:
        nome = r[col_nome].strip()
        cod = r["codigo_ibge"].strip()
        if "(" in nome and ")" in nome:
            todos_distritos.append({
                "codigo_ibge": cod,
                "nome": nome,
                "latitude": float(r["latitude"]),
                "longitude": float(r["longitude"]),
            })
    return todos_distritos


def requisitar_lote(lote, start_date: str, end_date: str, variaveis):
    params = {
        "latitude": ",".join(f"{m['latitude']:.5f}" for m in lote),
        "longitude": ",".join(f"{m['longitude']:.5f}" for m in lote),
        "start_date": start_date,
        "end_date": end_date,
        "daily": ",".join(variaveis),
        "models": "era5_seamless",
        "timezone": "America/Sao_Paulo",
    }
    for tentativa in range(1, MAX_TENTATIVAS + 1):
        try:
            resp = requests.get(URL_ARCHIVE, params=params, timeout=60)
            if resp.status_code == 429:
                espera = 20 * tentativa
                print(f"    [429] Aguardando {espera}s ({tentativa}/{MAX_TENTATIVAS})...")
                time.sleep(espera)
                continue
            resp.raise_for_status()
            dados = resp.json()
            return dados if isinstance(dados, list) else [dados]
        except Exception as e:
            espera = 5 * tentativa
            print(f"    [Erro] {e}. Tentando em {espera}s ({tentativa}/{MAX_TENTATIVAS})...")
            time.sleep(espera)
    raise RuntimeError(f"Falha ao baixar {start_date}..{end_date}")


def atualizar_historico_distritos(sigla: str, cfg: dict, distritos):
    pasta_hist = BASE_DIR / "dados" / sigla / "historico"
    pasta_tmp = pasta_hist / "tmp_distritos"
    pasta_tmp.mkdir(parents=True, exist_ok=True)

    arquivos = sorted(pasta_hist.glob(f"clima_{cfg['prefixo']}_*.csv.gz"), reverse=True)
    if not arquivos:
        print(f"[ERRO] Nenhum histórico encontrado em {pasta_hist}")
        return

    ontem = date.today() - timedelta(days=1)

    for arq in arquivos:
        ano_str = arq.name.replace(f"clima_{cfg['prefixo']}_", "").replace(".csv.gz", "")
        if not ano_str.isdigit():
            continue
        ano = int(ano_str)

        with gzip.open(arq, mode="rt", encoding="utf-8", newline="") as f:
            leitor = csv.reader(f)
            cabecalho = next(leitor)
            linhas_existentes = list(leitor)

        presentes = {linha[0] for linha in linhas_existentes if linha}
        faltantes = [d for d in distritos if d["codigo_ibge"] not in presentes]

        if not faltantes:
            print(f"[{sigla.upper()} {ano}] Todos os distritos já estão no arquivo. Pulando...")
            continue

        variaveis = [c for c in cabecalho if c not in COLUNAS_ID]
        inicio = date(ano, 1, 1)
        fim = min(date(ano, 12, 31), ontem)

        total_lotes = (len(faltantes) + TAMANHO_LOTE - 1) // TAMANHO_LOTE
        print(f"\n[{sigla.upper()} {ano}] Baixando {len(faltantes)} distritos novos ({inicio} -> {fim})...")

        arquivos_lotes = []
        for idx_lote in range(total_lotes):
            lote_num = idx_lote + 1
            lote = faltantes[idx_lote * TAMANHO_LOTE : (idx_lote + 1) * TAMANHO_LOTE]
            arq_lote = pasta_tmp / f"{sigla}_{ano}_lote_{lote_num:02d}.csv.gz"
            arquivos_lotes.append(arq_lote)

            if arq_lote.exists() and arq_lote.stat().st_size > 0:
                print(f"  Lote {lote_num}/{total_lotes} já salvo. Pulando...")
                continue

            print(f"  Lote {lote_num}/{total_lotes} ({len(lote)} distritos)...")
            respostas = requisitar_lote(lote, inicio.isoformat(), fim.isoformat(), variaveis)

            arq_lote_tmp = arq_lote.with_suffix(".gz.tmp")
            with gzip.open(arq_lote_tmp, mode="wt", newline="", encoding="utf-8") as f:
                escritor = csv.writer(f)
                escritor.writerow(cabecalho)
                for dist, item in zip(lote, respostas):
                    daily = item.get("daily", {})
                    datas = daily.get("time", [])
                    for idx, data_str in enumerate(datas):
                        linha = []
                        for col in cabecalho:
                            if col == "codigo_ibge":
                                linha.append(dist["codigo_ibge"])
                            elif col in ("municipio", "nome_municipio", "nome"):
                                linha.append(dist["nome"])
                            elif col in ("data", "time"):
                                linha.append(data_str)
                            else:
                                lst = daily.get(col, [])
                                val = lst[idx] if idx < len(lst) else None
                                linha.append("" if val is None else f"{float(val):.2f}")
                        escritor.writerow(linha)
            arq_lote_tmp.replace(arq_lote)

            if lote_num < total_lotes:
                time.sleep(PAUSA_ENTRE_LOTES)

        novas_linhas = []
        for arq_lote in arquivos_lotes:
            with gzip.open(arq_lote, mode="rt", encoding="utf-8", newline="") as f:
                leitor = csv.reader(f)
                next(leitor, None)
                novas_linhas.extend(list(leitor))

        arq_tmp = arq.with_suffix(".gz.tmp")
        with gzip.open(arq_tmp, mode="wt", encoding="utf-8", newline="") as f:
            escritor = csv.writer(f)
            escritor.writerow(cabecalho)
            escritor.writerows(linhas_existentes)
            escritor.writerows(novas_linhas)
        arq_tmp.replace(arq)

        for arq_lote in arquivos_lotes:
            if arq_lote.exists():
                arq_lote.unlink()

        print(f"[{sigla.upper()} {ano}] OK! +{len(novas_linhas):,} linhas adicionadas.")


def processar(sigla: str):
    sigla = sigla.lower().strip()
    if sigla not in ESTADOS:
        print(f"UF inválida: {sigla}")
        return

    cfg = ESTADOS[sigla]
    pasta = BASE_DIR / "dados" / sigla
    arq_cand = pasta / f"distritos_candidatos_{sigla}.csv"
    arq_mun = pasta / f"municipios_{cfg['prefixo']}.csv"

    candidatos = carregar_candidatos(arq_cand)
    if not candidatos:
        return

    distritos = integrar_no_csv_municipios(arq_mun, candidatos, cfg)
    atualizar_historico_distritos(sigla, cfg, distritos)


def main():
    ufs = sys.argv[1:] if len(sys.argv) > 1 else ["to", "go"]
    for uf in ufs:
        processar(uf)
    print("\n🎉 Integração de distritos concluída!")


if __name__ == "__main__":
    main()