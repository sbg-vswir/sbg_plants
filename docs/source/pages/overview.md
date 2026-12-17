# Overview

## The PLANTS vision

Decades of airborne imaging spectroscopy, from NASA's AVIRIS sensors to the NEON Airborne Observation
Platform, together with field trait surveys, offer a rich basis for developing trait retrieval algorithms
for EAGLE-VSWIR and other orbital missions. Yet each campaign was collected, processed and stored in its
own way, and there is no shared structure for using them together.

The community has called for this shared structure. At the 2024 SBG Team Meeting (TIM), the terrestrial
vegetation community identified these needs:

- Curated datasets for comparisons and evaluations
- Standardized, traceable, benchmark datasets with clear uncertainty reporting
- Data tools, cloud computing and clear protocols before launch

VSWIR-PLANTS was developed as a response to these needs, to provide that structure for the VSWIR terrestrial vegetation community. It is
an open-source PostgreSQL/PostGIS database that brings multiple airborne imaging spectroscopy campaigns into one curated, standardized
collection. Users can query the full collection to train broadly applicable models, or narrow it to a
single site, sensor, vegetation type, or based on other parameters of interest through the web app or the API.

```{image} ../_static/overview/vswir_plants_aggregator.svg
:alt: Airborne and field campaigns, with differing methods, formats and sensors, brought into one VSWIR PLANTS database
:width: 100%
```

## Features

- **Calibrated:** alongside at-sensor radiance, the database holds reflectance retrieved with a common
  atmospheric correction, ISOFIT, with its uncertainty.
- **Validated:** each upload is checked for required fields, allowed values, links between files and
  valid plot and pixel locations.
- **Comparable:** traits, units, methods and sample handling are recorded from controlled lists, so
  measurements from different places, times and lab approaches can be compared and combined.
- **Traceable:** every pixel links to its granule, sensor calibration and campaign, and DOIs record
  which datasets and methods to cite.
- **Standardized:** one data model for all campaigns, a common coordinate reference system for plot
  locations (EPSG:4326) and open file formats such as CSV and GeoJSON.
- **Interoperable:** users can query the database through an open API, combine PLANTS data with their
  own and evaluate their models.

## PLANTS team

The development of the VSWIR-PLANTS database is led by a core team from the Jet Propulsion Laboratory (JPL) and
NASA Goddard Space Flight Center (GSFC), with contributions from data providers including NSF's NEON, DOE, RMBL, and
EnSpec. If you would like to be a data provider, use the {doc}`request form <contribute/request>`.

The project is funded by the NASA Earth Science Division's Terrestrial Ecology Research Area within the Biosphere Program.

```{image} ../_static/overview/plants_team.jpg
:alt: The VSWIR-PLANTS core team
:width: 100%
```

## Current datasets

```{list-table}
:class: dd-vocab dd-datasets
:widths: 13 22 11 7 17 11 19
:header-rows: 1

* - Campaign
  - Region and ecosystem
  - Sensor
  - GSD
  - Acquisition dates
  - Repository
  - Dataset DOIs
* - SHIFT
  - Santa Barbara County, CA; Mediterranean shrubland, grassland, agriculture, riparian
  - AVIRIS-NG
  - 1–5 m
  - Feb–May 2022 (weekly); 14–15 Sept 2022
  - NASA Earthdata
  - To be added
* - East River 2018
  - Upper East River watershed, CO; montane meadows, shrubs, subalpine forest
  - NEON AOP NIS-1
  - 1 m
  - June 2018 (102 flightlines)
  - ESS-DIVE
  - [10.15485/1617204](https://doi.org/10.15485/1617204)
* - CHESS
  - Upper Gunnison basin, CO; montane meadows, subalpine forest
  - NEON AOP NIS-1
  - 1 m
  - 13 June–15 July 2025
  - ESS-DIVE
  - [10.15485/3017965](https://doi.org/10.15485/3017965)
* - NEON
  - Mixed ecosystems, United States
  - NIS-1, NIS-2, NIS-3
  - 1 m
  - 2016–2024
  - NEON
  - [10.48443/2pms-3530](https://doi.org/10.48443/2pms-3530) (DP1.10026.001)
```

See {doc}`campaign notes <campaigns/index>` for caveats on each dataset.

## Planned datasets

- AVUELO
- ABoVE
- EnSpec
- BioSCape
- ARES
