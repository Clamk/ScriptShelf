# Plate Studio

A Fiji tool to browse the images of a plate and export figures for reports: pick wells and
fields, give each channel its own display range and LUT, merge channels, add outlines and a
scale bar, export. Original images are never modified.

Version 4.2.2. Made for CX7 images; also reads Opera/Operetta, MetaXpress, Incucyte and
IN Cell file names.

## Install or update (Windows, no admin rights needed if Fiji is in your own folder)

1. Close the Plate Studio window if it is open.
2. Keep a copy of your current `jars\Lib\plate_studio_parts` folder and `plate_studio.py`.
3. Copy the two folders found in `fiji\` (`jars` and `scripts`) into your Fiji folder (the
   one that already contains `jars` and `scripts`), and accept to merge / replace.
4. First install only: restart Fiji, or Help > Refresh Menus.
5. Start it with **Plugins > CR > Plate Studio**. The window title must read v4.2.2.

To go back, close the window and put the copy from step 2 back.

## Use

1. **Setup > Browse...**: choose one plate's folder.
2. Channels are read from the file names (d0, d1...): rename them (e.g. DAPI), then Done.
3. Click wells, set each channel's range. **Auto from N images** gives one range for the plate.
4. Choose an export folder, tick what to export, **Export**.

Each export writes an `export_log_<date>.txt` next to the images: ranges, LUTs, scale bar and
sources, for a methods section. **Load settings...** reloads those settings from a log.

## Comparing brightness between wells

Keep **One range for all images**. An image can still be scaled on its own in two cases: its
channel has no range yet (the program asks before exporting), or it has another bit depth than
the images the range was set on. The final message then shows a WARNING, and the log marks
each such file `AUTO-SCALED ON ITS OWN`.

## Settings you may edit

`jars\Lib\plate_studio_parts\config.py`: `IMAGE_FOLDER` (where Browse starts),
`AUTO_SATURATION`, `AUTO_SAMPLE`, `DEFAULT_LUTS`, `LAYOUT`. Close and reopen Plate Studio to
apply; restarting Fiji is not needed.
