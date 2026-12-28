import csv
import io
import sys
from pathlib import Path
import requests

URL_MUNICIPIOS = (
    "https://raw.githubusercontent.com/kelvins/municipios-brasileiros/main/csv/municipios.csv"
)

# Mapa dos estados: sigla -> (codigo_uf IBGE, nome sem acento para arquivo, total esperado opcional)
ESTADOS = {
    "AC": ("12", "acre", 22),
    "AL": ("27", "alagoas", 102),
    "AP": ("16", "amapa", 16),
    "AM": ("13", "amazonas", 62),
    "BA": ("29", "bahia", 417),
    "CE": ("23", "ceara", 184),
    "DF": ("53", "distrito_federal", 1),
    "ES": ("32", "espirito_santo", 78),
    "GO": ("52", "goias", 246),
    "MA": ("21", "maranhao", 217),
    "MT": ("51", "mato_grosso", 141),
    "MS": ("50", "mato_grosso_do_sul", 79),
    "MG": ("31", "minas_gerais", 853),
    "PA": ("15", "para", 144),
    "PB": ("25", "paraiba", 223),
    "PR": ("41", "parana", 399),
    "PE": ("26", "pernambuco", 185),
    "PI": ("22", "piaui", 224),
    "RJ": ("33", "rio_de_janeiro", 92),
    "RN": ("24", "rio_grande_do_norte", 167),
    "RS": ("43", "rio_grande_do_sul", 497),
    "RO": ("11", "rondonia", 52),
    "RR": ("14", "roraima", 15),
    "SC": ("42", "santa_catarina", 295),
    "SP": ("35", "sao_paulo", 645),
    "SE": ("28", "sergipe", 75),
    "TO": ("17", "tocantins", 139),
}

BASE_DIR = Path(__file__).resolve().parent.parent


def baixar_estado(sigla: str):
    sigla = sigla.upper().strip()
    if sigla not in ESTADOS:
        print(f"Sigla inválida: '{sigla}'. Use uma UF válida (ex: TO, GO, SP).")
        sys.exit(1)

    codigo_uf, nome_arquivo, total_esperado = ESTADOS[sigla]
    pasta_estado = BASE_DIR / "dados" / sigla.lower()
    arquivo_saida = pasta_estado / f"municipios_{nome_arquivo}.csv"

    print(f"Baixando municípios brasileiros para filtrar {sigla} (codigo_uf == {codigo_uf})...")
    resp = requests.get(URL_MUNICIPIOS, timeout=30)
    resp.raise_for_status()

    conteudo = resp.content.decode("utf-8-sig")
    leitor = csv.DictReader(io.StringIO(conteudo))

    municipios = []
    for linha in leitor:
        if linha.get("codigo_uf", "").strip() == codigo_uf:
            municipios.append(
                {
                    "codigo_ibge": linha["codigo_ibge"].strip(),
                    "municipio": linha["nome"].strip(),
                    "latitude": float(linha["latitude"]),
                    "longitude": float(linha["longitude"]),
                    "codigo_uf": codigo_uf,
                    "uf": sigla,
                }
            )

    municipios.sort(key=lambda x: x["municipio"])

    total = len(municipios)
    if total != total_esperado:
        print(f"ATENÇÃO: esperava {total_esperado} municípios em {sigla}, encontrei {total}.")
    else:
        print(f"OK! Encontrados exatamente {total} municípios de {sigla}.")

    pasta_estado.mkdir(parents=True, exist_ok=True)
    colunas = ["codigo_ibge", "municipio", "latitude", "longitude", "codigo_uf", "uf"]

    with open(arquivo_saida, mode="w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, fieldnames=colunas)
        escritor.writeheader()
        escritor.writerows(municipios)

    print(f"Arquivo salvo em: {arquivo_saida}")
    print(f"\nPrimeiros 5 municípios de {sigla}:")
    for m in municipios[:5]:
        print(f"  - {m['codigo_ibge']} | {m['municipio']} ({m['latitude']}, {m['longitude']})")


def main():
    sigla = sys.argv[1] if len(sys.argv) > 1 else "TO"
    baixar_estado(sigla)


if __name__ == "__main__":
    main()