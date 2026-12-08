"""Contours IRIS -> docs/data/iris.pmtiles (tuiles vectorielles, un seul fichier statique).

Chaque polygone porte `idx`, son rang dans la liste triée des codes IRIS : c'est la clé
de jointure avec les fichiers d'indicateurs (docs/data/indicators/*.bin, même ordre).
"""
from pathlib import Path

import geopandas as gpd

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data/raw/iris/contours/CONTOURS-IRIS-PE_2025/contours-iris-pe.gpkg"
OUT = ROOT / "docs/data/iris.pmtiles"

gdf = gpd.read_file(SRC, columns=["code_iris", "nom_iris", "nom_commune"])
gdf = gdf.sort_values("code_iris").reset_index(drop=True)
assert gdf["code_iris"].is_unique and len(gdf) == 49_363, len(gdf)
gdf.insert(0, "idx", gdf.index.astype("int32"))

OUT.unlink(missing_ok=True)
gdf.to_file(
    OUT, driver="PMTiles", engine="pyogrio", layer="iris",
    MINZOOM=4, MAXZOOM=10,
    # sans ces plafonds relevés, GDAL supprime des polygones dans les tuiles nationales
    MAX_SIZE=4_000_000, MAX_FEATURES=200_000,
)
print(f"{OUT.relative_to(ROOT)} : {len(gdf)} IRIS, {OUT.stat().st_size / 1e6:.1f} Mo")
