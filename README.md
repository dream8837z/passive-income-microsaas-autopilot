# WealthStack: savings, dividend and rental calculators

Static site built by `microsaas_engine` and deployed to GitHub Pages (`/passive-income-microsaas-autopilot/`):
- Five page families with a section hub each: savings interest (`hysa/`), dividend income (`dividend/`),
  rental vs NNN lease (`property/`), SaaS subscribers (`saas/`), public-domain status guides (`pod/`), plus `apps/`.
- Four browser apps that keep data on the device: Clutch, PropYield, DiviFlow, PD-POD Studio.
- Shared design system (`microsaas_engine/web/ds/`, byte-identical copies of the hub originals) and an index
  policy (`index_policy.py`: family hub + 2 variants indexed, the rest canonical; R-01~05, R-16).
- Checks: `scripts/lint_copy.py dist`, `scripts/check_mobile.py`, `scripts/check_contrast.py --site microsaas`.

## Local Run & Test
```bash
python3 -m unittest discover -s tests -v
python3 -m microsaas_engine run
```
