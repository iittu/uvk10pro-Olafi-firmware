# GeoNav

Olafi v1.2.2 requires APRS RX 1.8 and GeoNav 0.8 for team mode. Press 1 to match numbered positions to callsigns, 0 to select Auto, MEM or GPS. Manual modes wait for the selected source.

GeoNav shows the bearing and approximate distance to a received position.
It checks the on-board GPS once a second. In Auto mode without a fix it uses the position
saved in the built-in APRS profile (MEM), even if APRS TX is not installed.

The left half is an azimuth dial, north up: a radial from home ends in an
arrow on the graduation at the target azimuth, and the target sits on it at
scale. The dotted range ring follows a 1-2-5 sequence so the target always
stays inside the dial. The right half shows the distance in large digits,
then `AZ` (whole degrees and 16-point direction), the target altitude, `EL`
(elevation over a flat horizon, for pointing an antenna) and `SCALE`, the
radius of the dotted range ring. The target identifier is shown in the status
line. Altitude and elevation are shown as `--` when the source packet has no
altitude.

## Use

1. Save a fallback point in the built-in APRS screen or APRS Edit.
2. Decode a position in **Sonde RS41**, **Sonde M10**, **Sonde M20** or
   **Sonde MRZ**, or receive a Mic-E or uncompressed position in **APRS RX**.
   Opened from the menu, Olafi v1.2.2 requires APRS RX 1.8 and GeoNav 0.8 for team mode. Press 1 to match numbered positions to callsigns, 0 to select Auto, MEM or GPS. Manual modes wait for the selected source.

GeoNav shows `NO TARGET` / `From Sonde/APRS RX`.
3. Press `MENU` in the receiver application to open GeoNav.
4. Press `EXIT` in GeoNav to return to that receiver application.

When entered from APRS RX, the RX indicator means GeoNav is listening
on the same frequency with the resident 8 kHz Bell 202 decoder. Valid
UI frames share the five-entry RX history. Only uncompressed or Mic-E
positions matching the full source callsign and SSID move the target.
Use LEFT/RIGHT to cycle through up to five distinct stations with positions,
seeded from the RX log. The oldest unselected station is replaced first.
The age (s, m, h) resets on every valid position from that exact callsign
and SSID, even if the coordinates are unchanged. A dash pair means the
older receiver did not supply a time. Update RX and GeoNav together.
No radio packets are written to flash. EXIT returns to the latest matching
position if retained, or the previous selection if there was no update.
Direct launches and sonde snapshots do not start APRS capture.
