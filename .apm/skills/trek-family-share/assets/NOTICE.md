# World outline asset

`world-110m.json` holds the country outlines the family-share map draws. It is
derived from [Natural Earth](https://www.naturalearthdata.com/) 1:110m Admin 0
countries, v5.1.2
(`nvkelso/natural-earth-vector/geojson/ne_110m_admin_0_countries.geojson`).

Natural Earth data is in the **public domain**; no permission is needed to use
or redistribute it. Credit: "Made with Natural Earth. Free vector and raster map
data @ naturalearthdata.com."

The file keeps only the polygon rings. Each ring is a flat list of longitude and
latitude pairs, rounded to one decimal, with consecutive duplicates removed.
Country names and every other property are dropped.
