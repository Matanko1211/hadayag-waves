# hadayag-waves

Every 3 hours a GitHub Action downloads the significant wave height (swh) forecast from
[ECMWF open data](https://www.ecmwf.int/en/forecasts/datasets/open-data) and publishes
`waves.json` on GitHub Pages for the "הים היום" page.

- Source: ECMWF open data, IFS wave model, licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- Changes: the value at the nearest sea grid point offshore of each spot, rounded to 0.1 m.
- No secrets, no personal data, no third-party Python packages (standard library + Ubuntu's eccodes tools).
- Actions are pinned to full commit SHAs; every job gets only the permissions it needs.
