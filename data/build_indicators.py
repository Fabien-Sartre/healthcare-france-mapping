"""Construit les indicateurs à l'IRIS pour le site : docs/data/indicators/*.bin,
docs/data/catalog.json et docs/data/correlations.json.

Entrées : data/raw/iris/ (voir data/download_iris.py).
Exécution :
    uv run --no-project --with pandas --with pyarrow --with numpy --with geopandas \
        --with pyogrio --with openpyxl python data/build_indicators.py
"""
import json
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import Geod

T0 = time.time()
RACINE = Path(__file__).resolve().parent.parent
RAW = RACINE / "data" / "raw" / "iris"
SORTIE = RACINE / "docs" / "data"

# ---------------------------------------------------------------- ordre des IRIS
# Contrat avec les tuiles : indice d'un IRIS = rang de son code trié (chaîne).
contours = gpd.read_file(RAW / "contours/CONTOURS-IRIS-PE_2025/contours-iris-pe.gpkg",
                         layer="contours_iris_pe").sort_values("code_iris", ignore_index=True)
CODES = pd.Index(contours.code_iris)
N = len(CODES)
assert N == 49363 and CODES.is_unique
# Surface géodésique (le fichier est en WGS84) : valable en métropole comme outre-mer.
geod = Geod(ellps="WGS84")
KM2 = np.array([abs(geod.geometry_area_perimeter(g)[0]) for g in contours.geometry]) / 1e6

# ---------------------------------------------------------------- recensement 2023
# Format long : une ligne par zone × modalités, la valeur est dans OBS_VALUE.
# Une « variable » est donc un filtre sur les dimensions.
_HORS_DIM = {"GEO", "GEO_OBJECT", "TIME_PERIOD", "FREQ", "TRIRIS", "LARGE_DISTRICT",
             "TYP_IRIS", "LAB_IRIS", "OBS_VALUE", "OBS_STATUS", "cle"}
_rp = {}


def R(jeu, **filtres):
    """Valeurs du jeu DS_RP_<jeu>_IRIS alignées sur CODES ; dimension non citée = total (_T)."""
    if jeu not in _rp:
        d = pd.read_parquet(RAW / f"rp2023/DS_RP_{jeu}_IRIS_2023.parquet")
        # Piège : GEO = code IRIS (9 car.) ou code commune (5 car.) pour les communes
        # non découpées, alors que les contours codent ces dernières <commune>0000.
        geo = d.GEO.astype(str)
        d["cle"] = geo.where(d.GEO_OBJECT != "COM", geo + "0000")
        _rp[jeu] = d, {c: set(d[c].unique()) for c in d.columns if c not in _HORS_DIM}
    d, dims = _rp[jeu]
    assert set(filtres) <= set(dims), (jeu, filtres)
    masque = np.ones(len(d), bool)
    for dim, valeurs in dims.items():
        if dim in filtres:
            assert filtres[dim] in valeurs, (jeu, dim, filtres[dim])
            masque &= (d[dim] == filtres[dim]).to_numpy()
        elif "_T" in valeurs:
            masque &= (d[dim] == "_T").to_numpy()
        else:
            assert len(valeurs) == 1, f"{jeu} : préciser {dim} parmi {valeurs}"
    s = d.loc[masque, ["cle", "OBS_VALUE"]]
    assert len(s) and s.cle.is_unique, (jeu, filtres)
    return s.set_index("cle").OBS_VALUE.reindex(CODES).to_numpy()


POP = R("POPULATION_PRINC")
assert abs(np.nansum(POP) - 68_094_280) < 1, np.nansum(POP)
assert np.isnan(POP).sum() == 144  # Mayotte, Saint-Martin, Saint-Barthélemy, Saint-Pierre-et-Miquelon

# ---------------------------------------------------------------- Filosofi 2021
# Géographie 2022 -> 2025 : on ne reprend que les purs recodages (fusions ou
# rétablissements de communes, nature 3) un pour un ; les redécoupages sont perdus.
modifs = pd.read_excel(RAW / "contours/reference_IRIS_geo2025/reference_IRIS_geo2025.xlsx",
                       sheet_name="Modifications_IRIS", header=5, dtype=str)
modifs = modifs.apply(lambda s: s.str.strip())  # certains IRIS_INI finissent par un saut de ligne
modifs = modifs[(modifs.ANNEE_MODIF.astype(int) >= 2023) & (modifs.IRIS_INI != modifs.IRIS_FIN)]
un_pour_un = modifs[(modifs.MODIF_IRIS == "3")
                    & (modifs.groupby("IRIS_INI").IRIS_FIN.transform("nunique") == 1)
                    & (modifs.groupby("IRIS_FIN").IRIS_INI.transform("nunique") == 1)]
RECODAGE = dict(zip(un_pour_un.IRIS_INI, un_pour_un.IRIS_FIN))


def _filosofi(base):
    d = pd.read_csv(RAW / f"filosofi/BASE_TD_FILO_IRIS_2021_{base}_CSV/BASE_TD_FILO_IRIS_2021_{base}.csv",
                    sep=";", dtype=str)
    perdus = ~d.IRIS.isin(CODES)
    d.loc[perdus, "IRIS"] = d.IRIS[perdus].map(RECODAGE)
    print(f"Filosofi {base} : {len(d)} IRIS, {perdus.sum()} hors géographie 2025 "
          f"dont {d.IRIS[perdus].notna().sum()} recodés")
    d = d.dropna(subset="IRIS").set_index("IRIS")
    assert d.index.is_unique and d.index.isin(CODES).all()
    # Secret statistique : « ns », « nd », « s », « so » deviennent NaN ; décimale = virgule.
    return d.apply(lambda s: pd.to_numeric(s.str.replace(",", "."), errors="coerce")).reindex(CODES)


_filo = pd.concat([_filosofi("DISP"), _filosofi("DEC")], axis=1)


def F(colonne):
    return _filo[colonne].to_numpy()


# ---------------------------------------------------------------- BPE 2025
_bpe = pd.read_csv(RAW / "bpe/ds_bpe_iris_2025_geo_2025/ds_bpe_iris_2025_geo_2025.csv", sep=";",
                   usecols=["GEO", "FACILITY_TYPE", "OBS_VALUE"], dtype={"GEO": str})
_total_bpe = _bpe.groupby("FACILITY_TYPE").OBS_VALUE.sum()
assert _total_bpe["D265"] == 61_263 and _total_bpe["D307"] == 20_334, _total_bpe[["D265", "D307"]]
_bpe = _bpe.pivot(index="GEO", columns="FACILITY_TYPE", values="OBS_VALUE")


def B(*types):
    """Nombre d'équipements par IRIS ; un IRIS absent du fichier en compte 0.
    Les équipements codés <commune>_IND (IRIS indéterminé) ne sont pas répartis."""
    return _bpe[list(types)].sum(axis=1).reindex(CODES).fillna(0).to_numpy()


# ---------------------------------------------------------------- table des indicateurs
THEMES = [("population", "Population"), ("age", "Âge"), ("menages", "Ménages et familles"),
          ("emploi", "Emploi"), ("diplomes", "Diplômes"), ("deplacements", "Déplacements"),
          ("logement", "Logement"), ("revenus", "Revenus"), ("sante", "Santé"),
          ("commerces", "Commerces et services"), ("sport_culture", "Sport et culture")]

# unité -> (multiplicateur, dénominateur minimal en dessous duquel la valeur est NaN)
UNITES = {"%": (100, 50), "pour 10 000 hab.": (1e4, 200), "hab./km²": (1, 0),
          "pour 100 jeunes de moins de 20 ans": (100, 50), "ans": (1, 50), "pers.": (1, 50),
          "pour 1 000 hab. de 80 ans ou plus": (1e3, 50),
          "pour 1 000 enfants de moins de 2 ans": (1e3, 20)}

RP, FILO, BPE = "INSEE, recensement 2023", "INSEE, Filosofi 2021", "INSEE, base permanente des équipements 2025"
N_FILO = ("Revenus 2021 ; disponible seulement dans les communes de 5 000 habitants ou plus, "
          "hors petits IRIS (secret statistique), Guadeloupe, Guyane et Mayotte.")
N_BPE = ("Rapporté aux habitants : les centres-villes et zones d'activité peu peuplés "
         "affichent des valeurs très élevées.")
N_LIB = "Lieux d'exercice des libéraux, pas des temps pleins. " + N_BPE

LOG_RP = dict(OCS="DW_MAIN", RP_MEASURE="DWELLINGS")
RES_PRINC = R("LOGEMENT_PRINC", **LOG_RP)
LOGEMENTS = R("LOGEMENT_PRINC", RP_MEASURE="DWELLINGS")
A15_64 = R("EMPLOI_LR_PRINC", AGE="Y15T64")
ACTIFS_OCC = R("ACTIVITE_PRINC")
NAVETTEURS = R("NAVETTES_PRINC")
DIPL = R("DIPLOMES_PRINC")
PCS15 = R("POPULATION_COMP")
MENAGES = R("MENAGES_COMP", RP_MEASURE="DWELLINGS")
FAMILLES = R("FAMILLE_COMP")

# (id, libellé, thème, groupe, unité, décimales, numérateur, dénominateur ou None, source, note)
INDICATEURS = [
    ("population", "Nombre d'habitants", "population", "population", "hab.", 0, POP, None, RP, None),
    ("pop_densite", "Densité de population", "population", "densite", "hab./km²", 0, POP, KM2, RP, None),
    ("part_immigres", "Immigrés", "population", "immigration", "%", 1, R("POPULATION_PRINC", IMMI="1"), POP, RP,
     "Immigré : né étranger à l'étranger, quelle que soit sa nationalité actuelle."),
    ("part_etrangers", "Étrangers", "population", "immigration", "%", 1, R("POPULATION_PRINC", NATIONALITY_TYPE="100"), POP, RP, None),
    ("part_hors_logement", "Habitants en établissement (Ehpad, foyer, internat…)", "population", "hors_logement", "%", 1,
     R("POPULATION_PRINC", HAR="11T23"), POP, RP, "Un seul établissement suffit à faire grimper la part d'un IRIS."),

    ("part_moins_15", "Moins de 15 ans", "age", "age", "%", 1, R("POPULATION_PRINC", AGE="Y_LT15"), POP, RP, None),
    ("part_moins_20", "Moins de 20 ans", "age", "age", "%", 1, R("POPULATION_PRINC", AGE="Y_LT20"), POP, RP, None),
    ("part_15_24", "15-24 ans", "age", "age", "%", 1, R("POPULATION_PRINC", AGE="Y15T24"), POP, RP, None),
    ("part_65_plus", "65 ans ou plus", "age", "age", "%", 1, R("POPULATION_PRINC", AGE="Y_GE65"), POP, RP, None),
    ("part_80_plus", "80 ans ou plus", "age", "age", "%", 1, R("POPULATION_PRINC", AGE="Y_GE80"), POP, RP, None),
    ("indice_vieillissement", "65 ans ou plus pour 100 jeunes", "age", "age", "pour 100 jeunes de moins de 20 ans", 0,
     R("POPULATION_PRINC", AGE="Y_GE65"), R("POPULATION_PRINC", AGE="Y_LT20"), RP, None),
    ("part_femmes_80_plus", "Femmes parmi les 80 ans ou plus", "age", "sexe_grand_age", "%", 1,
     R("POPULATION_PRINC", AGE="Y_GE80", SEX="F"), R("POPULATION_PRINC", AGE="Y_GE80"), RP, None),
    ("part_retraites", "Retraités", "age", "age", "%", 1, R("POPULATION_COMP", PCS="7"), PCS15, RP, None),

    ("taille_menages", "Personnes par ménage", "menages", "taille_menage", "pers.", 2,
     R("LOGEMENT_PRINC", OCS="DW_MAIN", RP_MEASURE="DWELLINGS_POPSIZE"), RES_PRINC, RP, None),
    ("part_menages_seuls", "Ménages d'une personne", "menages", "taille_menage", "%", 1,
     R("MENAGES_COMP", TPH="11", RP_MEASURE="DWELLINGS"), MENAGES, RP, None),
    ("part_80_plus_seuls", "80 ans ou plus vivant seuls", "menages", "isolement_grand_age", "%", 1,
     R("MENAGES_PRINC", RP_MEASURE="ONEPERS", AGE="Y_GE80", NOC="P1", OCS="DW_MAIN"),
     R("MENAGES_PRINC", RP_MEASURE="DWELLINGS_POPSIZE", AGE="Y_GE80", OCS="DW_MAIN"), RP, "Parmi ceux qui vivent à domicile, hors Ehpad."),
    ("part_familles_monoparentales", "Familles monoparentales", "menages", "famille", "%", 1, R("FAMILLE_COMP", TFN="1"), FAMILLES, RP, None),
    ("part_familles_nombreuses", "Familles de 3 enfants ou plus", "menages", "famille", "%", 1,
     R("FAMILLE_COMP", NCH="CH3_Y_LT25") + R("FAMILLE_COMP", NCH="CH_GE4_Y_LT25"), FAMILLES, RP, "Enfants de moins de 25 ans vivant au foyer."),

    ("part_cadres", "Cadres", "emploi", "categorie_sociale", "%", 1, R("POPULATION_COMP", PCS="3"), PCS15, RP, None),
    ("part_ouvriers", "Ouvriers", "emploi", "categorie_sociale", "%", 1, R("POPULATION_COMP", PCS="6"), PCS15, RP, None),
    ("taux_chomage", "Chômage", "emploi", "activite", "%", 1,
     R("EMPLOI_LR_PRINC", EMPSTA_ENQ="2", AGE="Y15T64"), R("EMPLOI_LR_PRINC", EMPSTA_ENQ="1T2", AGE="Y15T64"), RP,
     "Chômage déclaré au recensement, plus élevé que le taux officiel."),
    ("taux_chomage_jeunes", "Chômage des 15-24 ans", "emploi", "activite", "%", 1,
     R("EMPLOI_LR_PRINC", EMPSTA_ENQ="2", AGE="Y15T24"), R("EMPLOI_LR_PRINC", EMPSTA_ENQ="1T2", AGE="Y15T24"), RP,
     "Rapporté aux seuls jeunes actifs : les étudiants ne comptent pas."),
    ("taux_activite", "Actifs parmi les 15-64 ans", "emploi", "activite", "%", 1, R("EMPLOI_LR_PRINC", EMPSTA_ENQ="1T2", AGE="Y15T64"), A15_64, RP, None),
    ("taux_emploi_femmes", "Femmes en emploi", "emploi", "activite", "%", 1,
     R("EMPLOI_LR_PRINC", SEX="F", EMPSTA_ENQ="1", AGE="Y15T64"), R("EMPLOI_LR_PRINC", SEX="F", AGE="Y15T64"), RP, None),
    ("part_emplois_precaires", "Salariés en CDD, intérim ou stage", "emploi", "forme_emploi", "%", 1,
     R("ACTIVITE_PRINC", EMPFORM="22T27"), R("ACTIVITE_PRINC", EMPFORM="2"), RP, None),
    ("part_temps_partiel", "Emplois à temps partiel", "emploi", "temps_travail", "%", 1, R("ACTIVITE_PRINC", WKTIME="PT"), ACTIFS_OCC, RP, None),
    ("part_non_salaries", "Indépendants", "emploi", "forme_emploi", "%", 1, R("ACTIVITE_PRINC", EMPFORM="1"), ACTIFS_OCC, RP, None),

    ("part_sans_diplome", "Sans diplôme", "diplomes", "diplome", "%", 1, R("DIPLOMES_PRINC", EDUC="001T100_RP"), DIPL, RP,
     "Parmi les 15 ans ou plus ayant fini leurs études."),
    ("part_diplomes_sup", "Diplômés du supérieur", "diplomes", "diplome", "%", 1,
     R("DIPLOMES_PRINC", EDUC="500_RP") + R("DIPLOMES_PRINC", EDUC="600_RP") + R("DIPLOMES_PRINC", EDUC="700_RP"), DIPL, RP,
     "Parmi les 15 ans ou plus ayant fini leurs études."),
    ("part_bac5", "Bac+5 ou plus", "diplomes", "diplome", "%", 1, R("DIPLOMES_PRINC", EDUC="700_RP"), DIPL, RP,
     "Parmi les 15 ans ou plus ayant fini leurs études."),
    ("part_etudiants", "Élèves et étudiants", "diplomes", "etudes", "%", 1, R("EMPLOI_LR_PRINC", EMPSTA_ENQ="33", AGE="Y15T64"), A15_64, RP, None),
    ("scolarisation_18_24", "18-24 ans en études", "diplomes", "etudes", "%", 1,
     R("EDUCATION_PRINC", AGE="Y18T24", STUD="1"), R("EDUCATION_PRINC", AGE="Y18T24", STUD="_T"), RP,
     "Les étudiants sont comptés là où ils logent : les villes universitaires ressortent."),

    ("part_voiture", "Trajets domicile-travail en voiture", "deplacements", "mode_transport", "%", 1, R("NAVETTES_PRINC", TRANS="5"), NAVETTEURS, RP, None),
    ("part_transports_commun", "Trajets domicile-travail en transports en commun", "deplacements", "mode_transport", "%", 1, R("NAVETTES_PRINC", TRANS="6"), NAVETTEURS, RP, None),
    ("part_velo_marche", "Trajets domicile-travail à vélo ou à pied", "deplacements", "mode_transport", "%", 1,
     R("NAVETTES_PRINC", TRANS="3") + R("NAVETTES_PRINC", TRANS="2"), NAVETTEURS, RP, None),
    ("part_travail_hors_commune", "Actifs travaillant hors de leur commune", "deplacements", "lieu_travail", "%", 1, R("NAVETTES_PRINC", WORK_AREA="20_30"), NAVETTEURS, RP,
     "Dépend de la taille de la commune : presque tout le monde sort d'un village pour travailler."),
    ("part_menages_sans_voiture", "Ménages sans voiture", "deplacements", "mode_transport", "%", 1, R("LOGEMENT_PRINC", CARS="C0", **LOG_RP), RES_PRINC, RP, None),

    ("part_logements_vacants", "Logements vacants", "logement", "categorie_logement", "%", 1, R("LOGEMENT_PRINC", OCS="DW_VAC", RP_MEASURE="DWELLINGS"), LOGEMENTS, RP, None),
    ("part_residences_secondaires", "Résidences secondaires", "logement", "categorie_logement", "%", 1,
     R("LOGEMENT_PRINC", OCS="DW_SEC_DW_OCC", RP_MEASURE="DWELLINGS"), LOGEMENTS, RP, None),
    ("part_proprietaires", "Propriétaires", "logement", "statut_occupation", "%", 1, R("LOGEMENT_PRINC", TSH="100", **LOG_RP), RES_PRINC, RP, None),
    ("part_hlm", "Locataires HLM", "logement", "statut_occupation", "%", 1, R("LOGEMENT_PRINC", TSH="221", **LOG_RP), RES_PRINC, RP, None),
    ("part_appartements", "Appartements", "logement", "type_logement", "%", 1, R("LOGEMENT_PRINC", TDW="2", RP_MEASURE="DWELLINGS"), LOGEMENTS, RP, None),
    ("part_logements_avant_1946", "Logements d'avant 1946", "logement", "age_bati", "%", 1,
     R("LOGEMENT_PRINC", BUILD_END="Y_LT1919", **LOG_RP) + R("LOGEMENT_PRINC", BUILD_END="Y1919T1945", **LOG_RP),
     R("LOGEMENT_PRINC", BUILD_END="Y_LT2021", **LOG_RP), RP, "Résidences principales uniquement."),
    ("part_petits_logements", "Logements de moins de 40 m²", "logement", "taille_logement", "%", 1,
     R("LOGEMENT_PRINC", UFS="LT30", **LOG_RP) + R("LOGEMENT_PRINC", UFS="30T39", **LOG_RP), RES_PRINC, RP, "Résidences principales uniquement."),
    ("part_logements_suroccupes", "Logements suroccupés", "logement", "taille_logement", "%", 1,
     R("LOGEMENT_COMP", OCC_IND="MOD_OVER_OCC") + R("LOGEMENT_COMP", OCC_IND="SEV_OVER_OCC"), R("LOGEMENT_COMP"), RP,
     "Moins de pièces que la norme pour la taille du ménage ; un studio occupé par une personne seule compte."),
    ("anciennete_emmenagement", "Ancienneté dans le logement", "logement", "mobilite_residentielle", "ans", 1,
     R("LOGEMENT_PRINC", OCS="DW_MAIN", RP_MEASURE="DWELLING_L_STAY"), RES_PRINC, RP, None),

    ("revenu_median", "Niveau de vie médian", "revenus", "revenu", "€", 0, F("DISP_MED21"), None, FILO,
     "Revenu annuel après impôts et prestations, par unité de consommation. " + N_FILO),
    ("taux_pauvrete", "Taux de pauvreté", "revenus", "revenu", "%", 0, F("DISP_TP6021"), None, FILO, "Valeurs arrondies à l'unité par l'INSEE. " + N_FILO),
    ("revenu_1er_decile", "Niveau de vie des 10 % les plus modestes", "revenus", "revenu", "€", 0, F("DISP_D121"), None, FILO, N_FILO),
    ("rapport_interdecile", "Écart entre hauts et bas revenus", "revenus", "inegalites", "", 1, F("DISP_RD21"), None, FILO, N_FILO),
    ("indice_gini", "Inégalités de revenus (Gini)", "revenus", "inegalites", "", 3, F("DISP_GI21"), None, FILO,
     "De 0 (égalité parfaite) à 1. " + N_FILO),
    ("part_prestations_sociales", "Prestations sociales dans le revenu", "revenus", "revenu", "%", 1, F("DISP_PPSOC21"), None, FILO, N_FILO),
    ("part_minima_sociaux", "Minima sociaux dans le revenu", "revenus", "revenu", "%", 1, F("DISP_PPMINI21"), None, FILO, N_FILO),
    ("revenu_declare_median", "Revenu déclaré médian", "revenus", "revenu", "€", 0, F("DEC_MED21"), None, FILO,
     "Avant impôts et prestations, par unité de consommation. " + N_FILO),
    ("part_menages_imposes", "Ménages imposés", "revenus", "revenu", "%", 0, F("DEC_PIMP21"), None, FILO, N_FILO),

    ("medecins_generalistes_10k", "Médecins généralistes", "sante", "medecins_generalistes", "pour 10 000 hab.", 1, B("D265"), POP, BPE, N_LIB),
    ("infirmiers_10k", "Infirmiers libéraux", "sante", "infirmiers", "pour 10 000 hab.", 1, B("D281"), POP, BPE, N_LIB),
    ("kines_10k", "Kinésithérapeutes", "sante", "kines", "pour 10 000 hab.", 1, B("D279"), POP, BPE, N_LIB),
    ("dentistes_10k", "Dentistes", "sante", "dentistes", "pour 10 000 hab.", 1, B("D277"), POP, BPE, N_LIB),
    ("sages_femmes_10k", "Sages-femmes libérales", "sante", "sages_femmes", "pour 10 000 hab.", 1, B("D278"), POP, BPE, N_LIB),
    ("pharmacies_10k", "Pharmacies", "sante", "pharmacies", "pour 10 000 hab.", 1, B("D307"), POP, BPE, N_BPE),
    ("urgences_10k", "Services d'urgences", "sante", "hopital", "pour 10 000 hab.", 2, B("D106"), POP, BPE, "Très rares à l'échelle d'un IRIS. " + N_BPE),
    ("maternites_10k", "Maternités", "sante", "hopital", "pour 10 000 hab.", 2, B("D107"), POP, BPE, "Très rares à l'échelle d'un IRIS. " + N_BPE),
    ("centres_sante_10k", "Centres de santé", "sante", "centres_sante", "pour 10 000 hab.", 2, B("D108"), POP, BPE, N_BPE),
    ("maisons_sante_10k", "Maisons de santé", "sante", "maisons_sante", "pour 10 000 hab.", 2, B("D113"), POP, BPE, N_BPE),
    ("ehpad_1000_80_plus", "Ehpad et résidences pour personnes âgées", "sante", "ehpad", "pour 1 000 hab. de 80 ans ou plus", 1,
     B("D401"), R("POPULATION_PRINC", AGE="Y_GE80"), BPE, "Nombre d'établissements, pas de places ; leurs résidents comptent parmi les 80 ans ou plus."),
    ("creches_1000_moins_2", "Crèches et micro-crèches", "sante", "creches", "pour 1 000 enfants de moins de 2 ans", 1,
     B("D502", "D509"), R("POPULATION_PRINC", AGE="Y_LT2"), BPE, "Nombre d'établissements, pas de places ; peu fiable sous une cinquantaine d'enfants."),

    ("boulangeries_10k", "Boulangeries", "commerces", "boulangeries", "pour 10 000 hab.", 1, B("B207"), POP, BPE, N_BPE),
    ("boucheries_10k", "Boucheries-charcuteries", "commerces", "boucheries", "pour 10 000 hab.", 1, B("B204"), POP, BPE, N_BPE),
    ("supermarches_10k", "Supermarchés", "commerces", "supermarches", "pour 10 000 hab.", 1, B("B104", "B105"), POP, BPE, N_BPE),
    ("restaurants_10k", "Restaurants", "commerces", "restaurants", "pour 10 000 hab.", 1, B("A504"), POP, BPE, N_BPE),
    ("coiffeurs_10k", "Coiffeurs", "commerces", "coiffeurs", "pour 10 000 hab.", 1, B("A501"), POP, BPE, N_BPE),
    ("banques_10k", "Agences bancaires", "commerces", "banques", "pour 10 000 hab.", 1, B("A203"), POP, BPE, N_BPE),
    ("bureaux_poste_10k", "Bureaux de poste", "commerces", "poste", "pour 10 000 hab.", 1, B("A206"), POP, BPE,
     "Hors agences postales communales et relais chez les commerçants. " + N_BPE),
    ("stations_service_10k", "Stations-service", "commerces", "stations_service", "pour 10 000 hab.", 1, B("B316"), POP, BPE, N_BPE),
    ("ecoles_elementaires_10k", "Écoles élémentaires", "commerces", "ecoles", "pour 10 000 hab.", 1, B("C108", "C109"), POP, BPE,
     "Hors écoles uniquement maternelles ; favorise les petites communes, où une école suffit à un ratio élevé."),

    ("cinemas_10k", "Cinémas", "sport_culture", "cinemas", "pour 10 000 hab.", 2, B("F303"), POP, BPE, N_BPE),
    ("bibliotheques_10k", "Bibliothèques", "sport_culture", "bibliotheques", "pour 10 000 hab.", 1, B("F307"), POP, BPE, N_BPE),
    ("boulodromes_10k", "Boulodromes", "sport_culture", "boulodromes", "pour 10 000 hab.", 1, B("F102"), POP, BPE, N_BPE),
    ("tennis_10k", "Terrains de tennis", "sport_culture", "tennis", "pour 10 000 hab.", 1, B("F103"), POP, BPE, N_BPE),
    ("piscines_10k", "Piscines", "sport_culture", "piscines", "pour 10 000 hab.", 2, B("F101"), POP, BPE, N_BPE),
    ("gymnases_10k", "Gymnases", "sport_culture", "gymnases", "pour 10 000 hab.", 1, B("F121"), POP, BPE, N_BPE),
]

# ---------------------------------------------------------------- calcul et écriture
(SORTIE / "indicators").mkdir(parents=True, exist_ok=True)
for ancien in (SORTIE / "indicators").glob("*.bin"):
    ancien.unlink()

ids = [i[0] for i in INDICATEURS]
assert len(ids) == len(set(ids)) and {i[2] for i in INDICATEURS} <= {t for t, _ in THEMES}
pop_totale = np.nansum(POP)
valeurs, catalogue = {}, []
for id_, label, theme, groupe, unite, dec, num, den, source, note in INDICATEURS:
    if den is None:
        v = np.asarray(num, float).copy()
    else:
        k, mini = UNITES[unite]
        with np.errstate(divide="ignore", invalid="ignore"):
            v = k * num / den
        v[~(den >= mini) | ~(den > 0)] = np.nan
    v[np.isnan(POP)] = np.nan  # IRIS sans recensement : NaN partout
    ok = np.isfinite(v)
    assert ok.sum() > 1000 and not np.isinf(v).any(), id_
    if unite == "%":
        # tolérance : les effectifs sont des estimations pondérées, sommées en flottants
        assert v[ok].min() >= -1e-3 and v[ok].max() <= 100 + 1e-3, (id_, v[ok].min(), v[ok].max())
        v = np.clip(v, 0, 100)
    v32 = v.astype("<f4")
    assert len(v32) == N
    v32.tofile(SORTIE / "indicators" / f"{id_}.bin")
    assert (SORTIE / "indicators" / f"{id_}.bin").stat().st_size == 4 * N
    valeurs[id_] = v
    seuils = sorted(set(np.round(np.quantile(v[ok], np.arange(1, 7) / 7), dec + 1).tolist()))
    fiche = {"id": id_, "label": label, "theme": theme, "group": groupe, "unit": unite, "decimals": dec,
             "source": source, "coverage": round(ok.mean(), 4), "pop_coverage": round(np.nansum(POP[ok]) / pop_totale, 4),
             "breaks": seuils, "min": round(float(v[ok].min()), dec + 1), "max": round(float(v[ok].max()), dec + 1),
             "median": round(float(np.median(v[ok])), dec + 1)}
    if note:
        fiche["note"] = note
    catalogue.append(fiche)

(SORTIE / "catalog.json").write_text(json.dumps(
    {"n": N, "themes": [{"id": i, "label": l} for i, l in THEMES], "indicators": catalogue},
    ensure_ascii=False, allow_nan=False, indent=1), encoding="utf-8")

# ---------------------------------------------------------------- corrélations de Spearman
# Sans scipy : rangs pandas puis Pearson numpy, recalculés sur les IRIS communs à chaque paire.
df = pd.DataFrame(valeurs)
n_ind = len(ids)
rho = np.full((n_ind, n_ind), np.nan)
rho_p = np.full((n_ind, n_ind), np.nan)
eff = np.zeros((n_ind, n_ind), int)
iz = ids.index("pop_densite")
present = df.notna().to_numpy()
for a in range(n_ind):
    eff[a, a] = present[:, a].sum()
    rho[a, a] = 1
    rho_p[a, a] = np.nan if a == iz else 1
    for b in range(a + 1, n_ind):
        m = present[:, a] & present[:, b] & present[:, iz]  # densité absente = recensement absent
        eff[a, b] = eff[b, a] = m.sum()
        if m.sum() < 1000:
            continue
        with np.errstate(invalid="ignore", divide="ignore"):
            c = np.corrcoef(df.iloc[m, [a, b, iz]].rank().to_numpy().T)  # NaN si une série est constante
            rho[a, b] = rho[b, a] = c[0, 1]
            if iz not in (a, b):
                # corrélation partielle de rang, à densité égale
                rho_p[a, b] = rho_p[b, a] = (c[0, 1] - c[0, 2] * c[1, 2]) / np.sqrt((1 - c[0, 2] ** 2) * (1 - c[1, 2] ** 2))

rho, rho_p = rho.round(3), rho_p.round(3)
assert np.array_equal(rho, rho.T, equal_nan=True) and np.array_equal(rho_p, rho_p.T, equal_nan=True)
assert (np.diag(rho) == 1).all() and np.nanmax(np.abs(rho)) <= 1 and np.nanmax(np.abs(rho_p)) <= 1
assert np.isnan(rho_p[iz]).all()


def _liste(m):
    return [[None if np.isnan(x) else float(x) for x in ligne] for ligne in m]


(SORTIE / "correlations.json").write_text(json.dumps(
    {"ids": ids, "rho": _liste(rho), "rho_partial": _liste(rho_p), "n": eff.tolist()},
    allow_nan=False, separators=(",", ":")), encoding="utf-8")

# ---------------------------------------------------------------- bilan
print(f"\n{n_ind} indicateurs, N = {N}")
for t, l in THEMES:
    print(f"  {l} : {sum(i[2] == t for i in INDICATEURS)}")
print("Couvertures les plus faibles :",
      ", ".join(f"{f['id']} {f['coverage']:.0%}" for f in sorted(catalogue, key=lambda f: f["coverage"])[:6]))
groupes = [i[3] for i in INDICATEURS]
paires = [(abs(rho_p[a, b]), rho_p[a, b], rho[a, b], ids[a], ids[b]) for a in range(n_ind) for b in range(a + 1, n_ind)
          if groupes[a] != groupes[b] and not np.isnan(rho_p[a, b])]
print("\n10 corrélations partielles (à densité égale) les plus fortes entre groupes différents :")
for _, rp_, r_, a, b in sorted(paires, reverse=True)[:10]:
    print(f"  {rp_:+.3f} (brute {r_:+.3f})  {a} × {b}")
taille = sum(f.stat().st_size for f in (SORTIE / "indicators").glob("*.bin"))
print(f"\ndocs/data/indicators : {taille / 1e6:.1f} Mo ; durée {time.time() - T0:.0f} s ; assertions OK")
