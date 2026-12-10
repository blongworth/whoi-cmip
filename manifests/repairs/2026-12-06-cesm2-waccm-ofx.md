# Repair plan 2026-12-06-cesm2-waccm-ofx

| action | reason | n | download GB |
|---|---|---:|---:|
| quarantine | nc_empty+size_mismatch | 3 | 0.00 |

Quarantine-only subset of `2026-11-30-pilot`. The three CESM2-WACCM `Ofx`
files are empty placeholders; ESGF v20190227 lists them but the UCAR data
node returns 404 and there is no replica, so they are quarantined without a
replacement (decision 2026-12-06). Moves are planned with `plan_moves.py`
and need written approval.

## quarantine (3)

- `/proj/cmip6/data/cmip6/CMIP/NCAR/CESM2-WACCM/historical/r1i1p1f1/Ofx/areacello/gn/1/areacello_Ofx_CESM2-WACCM_historical_r1i1p1f1_gn.nc`
- `/proj/cmip6/data/cmip6/CMIP/NCAR/CESM2-WACCM/historical/r1i1p1f1/Ofx/deptho/gn/1/deptho_Ofx_CESM2-WACCM_historical_r1i1p1f1_gn.nc`
- `/proj/cmip6/data/cmip6/CMIP/NCAR/CESM2-WACCM/historical/r1i1p1f1/Ofx/volcello/gn/1/volcello_Ofx_CESM2-WACCM_historical_r1i1p1f1_gn.nc`
