"""Télécharge et extrait dans data/raw/iris/ les sources de build_indicators.py et des tuiles.

    uv run --no-project --with py7zr python data/download_iris.py           # saute l'existant
    uv run --no-project python data/download_iris.py --check                 # teste seulement les URL

py7zr n'est nécessaire que pour extraire les contours IGN (archive .7z).
"""
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

RAW = Path(__file__).resolve().parent / "raw" / "iris"
INSEE = "https://www.insee.fr/fr/statistiques/fichier"
MELODI = "https://api.insee.fr/melodi/file"
PE = "CONTOURS-IRIS-PE_3-0__GPKG_WGS84G_FRA_2025-01-01"
JEUX_RP = ["POPULATION_PRINC", "POPULATION_COMP", "LOGEMENT_PRINC", "LOGEMENT_COMP", "EMPLOI_LR_PRINC",
           "ACTIVITE_PRINC", "NAVETTES_PRINC", "DIPLOMES_PRINC", "EDUCATION_PRINC", "MENAGES_PRINC",
           "MENAGES_COMP", "FAMILLE_COMP"]

# (URL, fichier attendu sous data/raw/iris/, membre à extraire de l'archive ou None si téléchargement direct)
SOURCES = [
    # Contours IRIS petite échelle, géographie 2025 (celle du recensement 2023).
    # Ne pas prendre le GeoParquet IGN daté 2025-01-01 : il contient la géographie 2026.
    (f"https://data.geopf.fr/telechargement/download/CONTOURS-IRIS-PE/{PE}/{PE}.7z",
     "contours/CONTOURS-IRIS-PE_2025/contours-iris-pe.gpkg", "contours-iris-pe.gpkg"),
    (f"{INSEE}/7708995/reference_IRIS_geo2025.zip",
     "contours/reference_IRIS_geo2025/reference_IRIS_geo2025.xlsx", "reference_IRIS_geo2025.xlsx"),
    *[(f"{MELODI}/DS_RP_{j}_IRIS_2023/PARQUET", f"rp2023/DS_RP_{j}_IRIS_2023.parquet", None) for j in JEUX_RP],
    *[(f"{INSEE}/8229323/BASE_TD_FILO_IRIS_2021_{b}_CSV.zip",
       f"filosofi/BASE_TD_FILO_IRIS_2021_{b}_CSV/BASE_TD_FILO_IRIS_2021_{b}.csv", f"BASE_TD_FILO_IRIS_2021_{b}.csv")
      for b in ("DISP", "DEC")],
    (f"{INSEE}/8217527/ds_bpe_iris_2025_geo_2025.zip",
     "bpe/ds_bpe_iris_2025_geo_2025/ds_bpe_iris_2025_geo_2025.csv", "ds_bpe_iris_2025_geo_2025.csv"),
    ("https://www.insee.fr/fr/metadonnees/source/fichier/BPE25_table_passage.csv", "bpe/BPE25_table_passage.csv", None),
    ("https://www.insee.fr/fr/metadonnees/source/fichier/TYPEQU_2025.csv", "bpe/TYPEQU_2025.csv", None),
]


def ouvrir(url):
    # délai par lecture : l'API Melodi laisse parfois une connexion en suspens
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "data-fetch/1.0"}), timeout=60)


def telecharger(url, dest):
    partiel = dest.with_name(dest.name + ".part")
    with ouvrir(url) as r, open(partiel, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    partiel.replace(dest)


def extraire(archive, membre, dest):
    """Extrait un seul fichier, à plat (les archives IGN ont des chemins trop longs pour Windows)."""
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z, z.open(membre) as src, open(dest, "wb") as f:
            shutil.copyfileobj(src, f)
        return
    import py7zr
    with py7zr.SevenZipFile(archive) as a, tempfile.TemporaryDirectory() as tmp:
        cible = next(n for n in a.getnames() if n.endswith("/" + membre))
        a.extract(path=tmp, targets=[cible])
        shutil.move(Path(tmp) / cible, dest)


if "--check" in sys.argv:
    echecs = 0
    for url, _, _ in SOURCES:
        try:
            with ouvrir(url) as r:  # pas d'en-tête Range : l'API Melodi y répond par une erreur 504
                etat = r.status if r.read(1) else "vide"
        except Exception as e:  # on veut la liste complète des URL en panne
            etat, echecs = e, echecs + 1
        print(etat, url)
    sys.exit(1 if echecs else 0)

for url, chemin, membre in SOURCES:
    dest = RAW / chemin
    if dest.exists() and dest.stat().st_size:
        print("déjà présent :", chemin)
        continue
    dest.parent.mkdir(parents=True, exist_ok=True)
    print("téléchargement :", url)
    if membre is None:
        telecharger(url, dest)
    else:
        archive = RAW / "_archives" / url.rsplit("/", 1)[1]
        archive.parent.mkdir(parents=True, exist_ok=True)
        if not archive.exists():
            telecharger(url, archive)
        extraire(archive, membre, dest)
print("Terminé :", RAW)
