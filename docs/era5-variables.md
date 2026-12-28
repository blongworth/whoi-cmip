---
title: "ERA5 variables on the WHOI store"
format:
  typst:
    papersize: us-letter
    margin:
      x: 1in
      y: 1in
    fontsize: 10pt
---

ECMWF ERA5 reanalysis held under `/proj/cmip6/data/era5/reanalysis`. The
catalog uses Copernicus CDS names (e.g. `2m_temperature`). Source:
`manifests/products/era5.yaml`. Variables and date ranges checked against the
live catalog 2026-12-28.

## Holdings

### Single levels, 0.25° global

| Variables | Hourly | 6-hourly | Daily | Monthly |
|------------------------------|:---:|:---:|:---:|:---:|
| 10 m u/v wind, 2 m temperature, 2 m dewpoint, mean sea level pressure, surface pressure, sea surface temperature, evaporation, total precipitation, top net thermal radiation, total column water vapor, total column rain water, vertical integrals of eastward/northward water vapor, cloud liquid water and cloud frozen water fluxes, vertically integrated moisture divergence | ✓ | ✓ | | ✓ |
| Surface latent heat flux | ✓ | ✓ | ✓ | ✓ |
| Surface sensible heat flux, surface net solar radiation, surface net thermal radiation, top net solar radiation, eastward and northward turbulent surface stress | ✓ | | | ✓ |
| Instantaneous surface sensible heat flux | ✓ | ✓ | | |
| Waves: significant height (combined, wind waves, total swell), mean wave direction and period, mean direction and period of wind waves and of total swell, mean zero-crossing period, peak period | from 2015 | | | ✓ |
| Geopotential (surface; constant in time) | 2023–2025 | | | ✓ |
| Volumetric soil water, layers 1–4 | | | | ✓ |
| Land-sea mask | one static file | | | |

Hourly and monthly start in 1979 (except as noted) and run through September
2026; 6-hourly 1979–2022; daily 2022–2023. Net radiation at the top of the
atmosphere is top net solar plus top net thermal.

### Single levels, 1° (3-hourly, 1979–2021)

- 2 m temperature, surface pressure, top net thermal radiation
- Vertically integrated moisture divergence (regional subset)
- `tcw`: total column water and total column water vapor
- `uv10m`: 10 m u and v wind
- `vert-int`: six vertically integrated moisture fluxes

The last three each hold several variables in one file.

### Pressure levels

| Set | Variables | Frequency | Years |
|---|---|---|---|
| 0.25°, 37 levels | geopotential, temperature, specific humidity, u/v wind | 6-hourly; monthly | 1979–2022; 1979–Sep 2026 |
| 1°, 37 levels | u, v, specific humidity (`uvq`, one file) | 3-hourly | 1979–2021 |

### ERA5 and ERA5T

ECMWF publishes ERA5 in two stages:

- **ERA5T** (preliminary, `expver` `0005`): about 5 days behind real time.
- **Final ERA5** (`expver` `0001`): replaces ERA5T 2–3 months later. The two
  usually agree but have differed (Sep–Dec 2021 globally, Jul–Nov 2024 over
  the Alps).

`era5` holds final ERA5 only. The months it does not cover yet are in a
separate collection, `era5t` (`/proj/cmip6/data/era5t`, catalog
`whoi_era5t`): the same hourly and monthly variables (without hourly
geopotential) for about the last three months, updated weekly. Files are
removed from `era5t` once `era5` holds the same period as final.

To list what the live catalog holds:

```bash
python -c "import polars as pl; print(pl.read_csv('/proj/cmip6/catalog/live/whoi_era5.csv').select('variable_id','frequency','level').unique().sort('variable_id'))"
```

## Updates

- **Updated monthly, final ERA5 only:** 0.25° hourly single levels (except
  geopotential) and the monthly means (single and pressure levels), about
  three months behind real time.
- **Frozen:** all 6-hourly, 3-hourly and daily data, the 1° data, and hourly
  geopotential.
- **Changed in December 2026** after a PI review. Added, 1979 on: the six
  hourly variables in the sensible heat flux, radiation and stress row above,
  and the five of them that the monthly means lacked. Removed: 6-hourly soil
  water, 1° 6-hourly geopotential on 200/500/850 hPa, the monthly
  instantaneous surface sensible heat flux, and 47 identical yearly copies of
  the land-sea mask.
