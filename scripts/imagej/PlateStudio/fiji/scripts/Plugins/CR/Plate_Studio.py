# Plate Studio - starter (Fiji menu: Plugins > CR > Plate Studio)
#
# The program is in Fiji.app/jars/Lib/ (Fiji's place for shared Python code):
# plate_studio.py + the folder plate_studio_parts/.
# Menu scripts must stay small (Fiji refuses those over 100,000 characters).
import plate_studio
reload(plate_studio)      # picks up an update without restarting Fiji
plate_studio.launch()
