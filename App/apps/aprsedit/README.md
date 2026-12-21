# APRS Edit 1.7

Version 1.7 follows the Olafi display language. Menu labels and editing
hints change with it. The station profile and transmitted text stay unchanged.

The SSID, latitude, longitude and path editors show their keys while editing.
An underline marks the next digit when editing coordinates.

On Olafi v1.3.4 or v1.3.5 press 0 from built-in APRS or APRS TX 1.13 to open the
shared station editor. The first launch imports customized legacy APC7
settings through the read-only proxy. The resident call and position
take precedence. The two schedules remain independent.

## Index

The application opens on a profile summary styled after the Fusion menu. The
left pane scrolls through the previous, current and next entries among
`Call`, `SSID`, `Lat`, `Lon`, `Path`, `Symbol`, `Comm.`, `Device`, `Source`; the wider right pane
shows the complete current value in the normal font used during editing,
avoiding a size change when the field is opened. The selected label keeps the
Fusion menu's 8×16 font. Coordinates include degree/minute spacing and their
hemisphere, and the complete longest path uses two lines. The symbol view also
shows its graphical preview, while the comment view shows the whole comment
in the font used to edit it.

| Key | Action |
|---|---|
| `UP` / `DOWN` | Select a field; hold to repeat |
| `MENU` | Open the selected editor |
| `EXIT` | Save the profile if it changed. Return to the page that opened the editor |

`MENU` locks the selected entry in the left pane and edits its draft directly
in the right pane. `MENU` then validates that field and returns to navigation;
`EXIT` discards that field's draft. The comment and preset selector use the
same right pane. Exit the index to commit confirmed fields to flash.

## Fields

- `CALLSIGN`: T9 uppercase entry, `*` toggles `ABC`/`123`, a long number key
  inserts its digit, `F` deletes, and `UP`/`DOWN` moves the cursor, wrapping
  between both ends of the text. The cursor stays on a multi-tap character
  until it settles. A callsign is required for transmission.
- `SSID`: number keys set 0-9; `UP`/`DOWN` covers the complete 0-15 range.
- `LATITUDE` / `LONGITUDE`: number keys replace and advance, `UP`/`DOWN` moves the digit
  cursor, and `*` toggles N/S or E/W. Invalid coordinates cannot be validated.
- `PATH`: `UP`/`DOWN` selects `DIRECT`, `WIDE1-1`, `WIDE1-1,WIDE2-1` or
  `ARISS`.
- `DEVICE` sets the AX.25 destination identifier, 1–6 uppercase letters or digits.
- `SOURCE` selects GPS (automatic power, wait for a fix) or MEM (saved point).
- `SYMBOL`: `UP`/`DOWN` cycles through the 48 APRS table/code pairs with their
  20 × 20 pixel preview and table position; a number key jumps to symbol
  1, 6, 11 ... 46.
- `COMMENT`: 64-character T9 editor in the normal font, six rows of 11
  characters without scrolling, shown the same way in the index. Its length and the input mode sit in two capsules below. `*` cycles `ABC`, `abc`, `123`;
  long number keys insert digits; `F` deletes; `UP`/`DOWN` moves the cursor
  and wraps between the start and the end.
  `PTT` opens `CUSTOM` and four predefined messages. The custom draft remains
  available after previewing a template.
