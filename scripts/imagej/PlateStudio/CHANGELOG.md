# Changelog

## 4.2.2 - 2026-12-23

- Exporting into the folder that holds the original images no longer hides them at the next
  scan. The program proposes a `Plate Studio export` subfolder instead, and folders already
  affected open normally again (the files listed in the log are left out, not the originals).
- "One range for all images": asks before exporting a channel that has no range yet, and
  reports every image scaled on its own, at the end of the export and in the log.
- A min or max typed without pressing Enter is now used by the export.
- "Auto from N images", used while an image of another bit depth was on screen, could show one
  range and export another. Fixed.
- MetaXpress files with a unique ID after the channel are grouped into image sets.
- Setup's Browse... can start in a folder of your choice (`IMAGE_FOLDER` in config.py).

## 4.2.1

- Version received for review; starting point of this repository.
