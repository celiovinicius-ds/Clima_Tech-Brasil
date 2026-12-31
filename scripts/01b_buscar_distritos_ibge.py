import csv
import math
import sys
import time
from pathlib import Path
import requests

BASE_DIR = Path(__file__).resolve().parent.parent

ESTADOS = {
    "go": {"codigo_uf": "52", "nome_uf": "Goiás", "prefixo": "goias"},
    "to": {"codigo_uf": "17", "nome_uf": "Tocantins", "prefixo": "tocantins"},
}

DISTANCIA_MINIMA_KM = 12.0
URL_NOMINATIM = "https://nominatim.openstreetmap.org/search"
HEADERS = {"User-Agent": "ClimaTech-Brasil/1.0 (https://github.com/celiovinicius-ds/Clima_Tech-Brasil)"}


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def carregar_sedes(caminho_csv: Path):
    sedes = {}
    codigos_existentes = set()
    with open(caminho_csv, mode="r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cod = row["codigo_ibge"].strip()
            codigos_existentes.add(cod)
            nome = (row.get("nome") or row.get("municipio") or "").strip()
            sedes[cod] = {
                "nome": nome,
                "lat": float(row["latitude"]),
                "lon": float(row["longitude"]),
            }
    return sedes, codigos_existentes


def geocodificar_distrito(distrito: str, municipio: str, nome_uf: str):
    consulta = f"{distrito}, {municipio}, {nome_uf}, Brasil"
    params = {"q": consulta, "format": "json", "limit": 1, "countrycodes": "br"}
    try:
        r = requests.get(URL_NOMINATIM, params=params, headers=HEADERS, timeout=20)
        if r.status_code != 200:
            return None
        dados = r.json()
        if not dados:
            return None
        return float(dados[0]["lat"]), float(dados[0]["lon"])
    except Exception:
        return None


def processar_estado(sigla: str):
    sigla = sigla.lower().strip()
    if sigla not in ESTADOS:
        print(f"UF inválida: {sigla}")
        return

    cfg = ESTADOS[sigla]
    pasta = BASE_DIR / "dados" / sigla
    arq_mun = pasta / f"municipios_{cfg['prefixo']}.csv"
    arq_saida = pasta / f"distritos_candidatos_{sigla}.csv"

    sedes, codigos_existentes = carregar_sedes(arq_mun)

    url_ibge = f"https://servicodados.ibge.gov.br/api/v1/localidades/estados/{cfg['codigo_uf']}/distritos"
    print(f"\n=== {cfg['nome_uf']} ({sigla.upper()}) — buscando distritos no IBGE ===")
    resp = requests.get(url_ibge, timeout=30)
    resp.raise_for_status()
    distritos_ibge = resp.json()

    candidatos = []
    for item in distritos_ibge:
        nome_dist = item["nome"].strip()
        cod_dist = str(item["id"]).strip()
        mun = item["municipio"]
        nome_mun = mun["nome"].strip()
        cod_mun = str(mun["id"]).strip()

        # Ignora distrito-sede (mesmo nome do município) ou código já existente
        if nome_dist.lower() == nome_mun.lower() or cod_dist in codigos_existentes:
            continue
        candidatos.append((cod_dist, nome_dist, cod_mun, nome_mun))

    print(f"Encontrados {len(candidatos)} distritos não-sede. Buscando coordenadas (>= {DISTANCIA_MINIMA_KM} km)...")

    encontrados = []
    for idx, (cod_dist, nome_dist, cod_mun, nome_mun) in enumerate(candidatos, start=1):
        print(f"  [{idx}/{len(candidatos)}] {nome_dist} ({nome_mun})...", end=" ", flush=True)
        coord = geocodificar_distrito(nome_dist, nome_mun, cfg["nome_uf"])
        time.sleep(1.1)  # respeita limite oficial de 1 req/s do Nominatim

        if not coord:
            print("não encontrado")
            continue

        lat, lon = coord
        sede = sedes.get(cod_mun)
        if not sede:
            print("sede sem coord")
            continue

        dist_km = haversine_km(sede["lat"], sede["lon"], lat, lon)
        # Filtra longe demais (> 150 km costuma ser homônimo errado) ou perto demais (< 12 km = mesmo pixel)
        if dist_km < DISTANCIA_MINIMA_KM:
            print(f"{dist_km:.1f} km (muito perto da sede)")
            continue
        if dist_km > 150.0:
            print(f"{dist_km:.1f} km (suspeito/homônimo)")
            continue

        print(f"OK! {dist_km:.1f} km ({lat:.5f}, {lon:.5f})")
        encontrados.append({
            "codigo_ibge": cod_dist,
            "nome": f"{nome_dist} ({nome_mun})",
            "municipio_sede": nome_mun,
            "latitude": f"{lat:.5f}",
            "longitude": f"{lon:.5f}",
            "distancia_km": f"{dist_km:.1f}",
            "uf": sigla.upper(),
        })

    encontrados.sort(key=lambda x: x["nome"])
    with open(arq_saida, mode="w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(
            f,
            fieldnames=["codigo_ibge", "nome", "municipio_sede", "latitude", "longitude", "distancia_km", "uf"],
        )
        escritor.writeheader()
        escritor.writerows(encontrados)

    print(f"\n[OK] {len(encontrados)} distritos válidos (>= {DISTANCIA_MINIMA_KM} km) salvos em: {arq_saida}")


def main():
    ufs = sys.argv[1:] if len(sys.argv) > 1 else ["to", "go"]
    for uf in ufs:
        processar_estado(uf)


if __name__ == "__main__":
    main()