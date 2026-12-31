import csv
import gzip
import time
from collections import defaultdict
from pathlib import Path

import requests

URL_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
ANO = 2026
TAMANHO_LOTE = 35
COLUNAS_ID = {"codigo_ibge", "municipio", "nome_municipio", "nome", "data", "time"}

ESTADOS = [
    ("TO", Path("dados/to/municipios_tocantins.csv"), Path(f"dados/to/historico/clima_tocantins_{ANO}.csv.gz")),
    ("GO", Path("dados/go/municipios_goias.csv"), Path(f"dados/go/historico/clima_goias_{ANO}.csv.gz")),
]


def carregar_municipios(caminho: Path) -> dict[str, dict]:
    locais = {}
    with open(caminho, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            cod = r["codigo_ibge"].strip()
            nome = (r.get("nome") or r.get("municipio") or "").strip()
            lat = (r.get("latitude") or r.get("lat") or "").strip()
            lon = (r.get("longitude") or r.get("lon") or r.get("lng") or "").strip()
            locais[cod] = {"codigo_ibge": cod, "nome": nome, "lat": lat, "lon": lon}
    return locais


def requisitar_lote(lote: list[dict], vars_daily: list[str]) -> list[dict]:
    params = {
        "latitude": ",".join(item["lat"] for item in lote),
        "longitude": ",".join(item["lon"] for item in lote),
        "start_date": f"{ANO}-01-01",
        "end_date": f"{ANO}-12-31",
        "daily": ",".join(vars_daily),
        "models": "era5_seamless",
        "timezone": "America/Sao_Paulo",
    }
    for tentativa in range(1, 7):
        try:
            resp = requests.get(URL_ARCHIVE, params=params, timeout=90)
            if resp.status_code == 429:
                espera = 20 * tentativa
                print(f"    [429] Aguardando {espera}s ({tentativa}/6)...")
                time.sleep(espera)
                continue
            resp.raise_for_status()
            dados = resp.json()
            return dados if isinstance(dados, list) else [dados]
        except Exception as e:
            espera = 5 * tentativa
            print(f"    [Erro] {e}. Tentando em {espera}s ({tentativa}/6)...")
            time.sleep(espera)
    raise RuntimeError("Falha após 6 tentativas na API Open-Meteo.")


def completar_estado(uf: str, arq_mun: Path, arq_ano: Path):
    locais = carregar_municipios(arq_mun)

    linhas_existentes = []
    chaves_existentes = set()
    datas_por_cod = defaultdict(set)

    with gzip.open(arq_ano, "rt", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        col_data = "data" if "data" in fieldnames else "time"
        col_nome = next((c for c in ("nome_municipio", "municipio", "nome") if c in fieldnames), None)
        vars_daily = [c for c in fieldnames if c not in COLUNAS_ID]

        for r in reader:
            cod = r["codigo_ibge"].strip()
            dt = r[col_data].strip()
            if cod and dt:
                chaves_existentes.add((cod, dt))
                datas_por_cod[cod].add(dt)
            linhas_existentes.append(r)

    max_dias = max((len(v) for v in datas_por_cod.values()), default=0)
    faltantes = [
        info for cod, info in sorted(locais.items())
        if len(datas_por_cod.get(cod, set())) < max_dias
    ]

    print(f"\n=== {uf} ({ANO}) ===")
    if not faltantes:
        print(f"  Já está 100% completo ({len(locais)}/{len(locais)} locais — {max_dias} dias).")
        return

    print(f"  {len(faltantes)} locais incompletos (meta: {max_dias} dias). Baixando...")
    adicionadas = 0

    for i in range(0, len(faltantes), TAMANHO_LOTE):
        lote = faltantes[i : i + TAMANHO_LOTE]
        n_lote = i // TAMANHO_LOTE + 1
        total_lotes = (len(faltantes) + TAMANHO_LOTE - 1) // TAMANHO_LOTE
        print(f"  Lote {n_lote}/{total_lotes} ({len(lote)} locais)...")

        respostas = requisitar_lote(lote, vars_daily)
        for info, resp in zip(lote, respostas):
            daily = resp.get("daily", {})
            datas = daily.get("time", [])
            for idx, dt in enumerate(datas):
                chave = (info["codigo_ibge"], dt)
                if chave in chaves_existentes:
                    continue
                nova = {"codigo_ibge": info["codigo_ibge"], col_data: dt}
                if col_nome:
                    nova[col_nome] = info["nome"]
                for var in vars_daily:
                    valores = daily.get(var, [])
                    val = valores[idx] if idx < len(valores) else ""
                    nova[var] = "" if val is None else val
                linhas_existentes.append(nova)
                chaves_existentes.add(chave)
                adicionadas += 1

        if i + TAMANHO_LOTE < len(faltantes):
            time.sleep(2.0)

    linhas_existentes.sort(key=lambda r: (r[col_data], r["codigo_ibge"]))

    arq_tmp = arq_ano.with_suffix(".gz.tmp")
    with gzip.open(arq_tmp, "wt", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(linhas_existentes)
    arq_tmp.replace(arq_ano)

    print(f"  [OK] +{adicionadas:,} linhas adicionadas em {arq_ano}!")


if __name__ == "__main__":
    for uf, arq_mun, arq_ano in ESTADOS:
        completar_estado(uf, arq_mun, arq_ano)
    print("\n🎉 Ano 2026 completo para TO e GO!")