# Carte statistique de la France

France cut into its 49,363 IRIS (INSEE's sub-municipal units: a neighbourhood of about 2,000 residents in cities, the whole commune elsewhere), with 82 open-data indicators and a correlation finder.

Pick an indicator: the map shows where it is high, and a list shows which other indicators vary with it from one IRIS to the next, raw or at equal population density. Pick a second one to get the scatter plot.

**Live site:** https://fabien-sartre.github.io/healthcare-france-mapping/

The site is static: no backend, no API key. Geometry is one PMTiles file read by HTTP range requests; each indicator is one small binary file loaded on demand.

## How it works

```
data/download_iris.py     fetches the sources into data/raw/iris/ (about 1.5 GB, gitignored)
data/build_tiles.py       IRIS contours -> docs/data/iris.pmtiles (vector tiles, zoom 4 to 10)
data/build_indicators.py  census, income and facilities -> docs/data/indicators/*.bin,
                          catalog.json (labels, units, class breaks) and correlations.json
docs/                     the site: MapLibre GL + PMTiles, plain JS, no build step
serve.py                  local server with HTTP range support
```

The join between geometry and data is positional: every polygon in the tiles carries `idx`, its rank in the sorted list of IRIS codes, and every indicator file is a float32 array in that same order (NaN = no data). Switching indicator only recolours the polygons already on screen.

**Adding an indicator** means adding one row to the declarative table in `data/build_indicators.py` (id, label, theme, group, unit, numerator, denominator) and re-running it. The catalogue, class breaks and correlations follow.

## Correlations

Spearman rank correlations over the IRIS that have both values, computed once in the pipeline. "À densité égale" is the partial rank correlation controlling for population density: without it, almost every pair reduces to city versus countryside. Indicators that are mechanically linked (two age shares, two income measures) share a `group` and are never listed against each other.

These are correlations between areas. They say nothing about individuals, and nothing about causes.

## Data

| Source | Vintage | Use |
|--------|---------|-----|
| [Contours IRIS](https://geoservices.ign.fr/contoursiris) (IGN, INSEE) | geography 2025 | polygons |
| Recensement de la population, IRIS files (INSEE) | 2023 | population, age, households, employment, education, commuting, housing |
| Filosofi, IRIS files (INSEE) | 2021 | income, poverty, inequality |
| Base permanente des équipements (INSEE) | 2025 | health professionals, shops, services, sport and culture |

All under Licence Ouverte 2.0. Known limits, also stated on the site:

- Income is only published for communes of 5,000 residents or more: 29 % of IRIS, 57 % of the population.
- Facilities are counted per 10,000 residents, so sparsely inhabited town centres and business parks show extreme values.
- A rate is not computed on fewer than 50 people or dwellings; facility ratios need at least 200 residents.
- Mayotte, Saint-Martin, Saint-Barthélemy and Saint-Pierre-et-Miquelon have contours but no census data.

## Run locally

```bash
python serve.py            # http://localhost:8000
```

`python -m http.server` will not work: it does not support the range requests PMTiles needs.

Rebuild the data:

```bash
uv sync
uv run python data/download_iris.py      # skips files already present
uv run python data/build_tiles.py        # about 1 min
uv run python data/build_indicators.py   # about 1 min, asserts national totals
```
