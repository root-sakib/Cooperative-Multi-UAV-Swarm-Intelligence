MULTI-UAV SWARM DEMONSTRATION - NO CESIUM ION VERSION
=====================================================

This is a separate project folder. It does not overwrite your previous V11/V12 files.
It includes your V12 controller and a replacement embedded Cesium bridge.

WHY THIS VERSION:
Your screenshot shows that the Cesium viewer starts, but the imagery/building requests
from Cesium Ion do not produce the old view. This project removes Cesium Ion from the
map startup path entirely.

MAP IMPLEMENTATION:
- CesiumJS is pinned to version 1.124.0 (not the moving @latest CDN alias).
- OpenStreetMap raster tiles provide the map imagery.
- OpenStreetMap building footprints are requested from the Overpass API and rendered
  as extruded 3D Cesium polygons. This does not require a Cesium Ion token.
- If Overpass is unreachable, clearly-labelled illustrative 3D demo blocks are shown.
- Terrain is the Cesium ellipsoid, not real-world elevation terrain. Do not describe
  the fallback blocks as real GIS buildings or measured terrain.
- Drone updates, mission target selection, and the existing Python/pywebview bridge
  are retained from the original project structure.

REQUIREMENTS:
- Windows 10/11
- Python 3.10 or newer recommended
- Internet access for CesiumJS CDN, OpenStreetMap tiles, and (for real OSM buildings)
  Overpass API. No Cesium Ion account/token is required.
- Microsoft Edge WebView2 Runtime (normally present on current Windows 11 systems)

HOW TO RUN:
1. Extract this entire folder to a normal writable location, e.g. Desktop.
2. Double-click run_windows.bat, or run these commands in this folder:
       py -m pip install -r requirements.txt
       py swarm_controller_v12.py
3. Set the UAV count, set a mission target, and use the existing takeoff/mission controls.

TROUBLESHOOTING:
- If the Python window opens but the map area is blank, check internet access to
  unpkg.com and tile.openstreetmap.org.
- If the map appears but the status says illustrative demo buildings, Overpass API
  could not be reached. The demo geometry is local and should still show in 3D.
- If the map status says Cesium startup error, take a screenshot of the status and
  the terminal window and share it.

RESEARCH INTEGRITY:
This is a visualization/simulation. The map geometry and simulated UAV telemetry are
not real aircraft data. Use the Results page for actual recorded simulation metrics;
do not present illustrative geometry as experimental evidence.


BUILDING FALLBACK UPDATE:
This build improves the local fallback used when Overpass returns HTTP 502 or
other errors. It creates a denser 5x7 set of synthetic extruded building models
plus four taller landmarks, zooms the initial camera closer, and preserves a
status label identifying the geometry as synthetic. These are demonstration
objects, not real building measurements or GIS data. The original controller,
takeoff/landing, target selection, drone synchronization, and camera preview
code are unchanged.


CESIUM ION TOKEN SETUP (OPTIONAL, RECOMMENDED)
------------------------------------------------
Open PowerShell in this project folder and set your NEW token for this session:

  $env:CESIUM_ION_TOKEN = "PASTE_YOUR_NEW_TOKEN_HERE"

Then run the project using run_windows.bat from that same PowerShell window.
The token is read from the environment and injected into the embedded Cesium
page at runtime. It is not saved in the Python source or project archive.

A valid token with access to the relevant Cesium Ion assets is required for
World Terrain, World Imagery and Cesium OSM 3D Buildings. If Ion access fails,
the project retains OpenStreetMap imagery and tries Overpass building data,
then uses clearly labelled illustrative buildings.

SECURITY
--------
Never commit or share your Cesium Ion token. Revoke any token previously
included in a source file or uploaded archive.
