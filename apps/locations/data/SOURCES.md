# Location data source

`rwanda_locations.json` contains the administrative hierarchy of Rwanda:

- 5 provinces, 30 districts, 416 sectors, 2,142 cells, 14,816 villages.
- Original source: National Institute of Statistics of Rwanda (NISR),
  "List of Villages" (2019-07), published under CC-BY-4.0.
- Dataset copy: https://github.com/Derrick-MUGISHA/Rwanda-Province-District-Sector-Cell-Village---in-Rwanda
  (`data/rwanda-administrative.json`).

The `seed_locations` management command imports this file and adds a curated
list of named towns and bus terminals (`Place`) that map to the verified
districts. Places do not invent sector/Cell links.
