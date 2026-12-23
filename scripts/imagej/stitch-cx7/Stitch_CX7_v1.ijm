// =====================================================================
// Stitch CX7 v1  (Stitch_CX7_v1.ijm - version 1.0, 3 December 2026)
// Stitches CellInsight CX7 tiles into one image per well, placing each
// tile at its real stage position (exported from the scan's .mdb).
// Replaces Stitch_CX7_from_positions.ijm (move that one to archive/).
//
// HOW TO USE
//   1. Run the macro. Choose the tile folder, the positions file and an
//      output folder. Your last choices are remembered.
//   2. Check what the macro detected (plate, wells, fields, channels,
//      grid). Untick wells to skip; choose a test well (one with tissue).
//   3. The test well is stitched and shown with tile borders and field
//      numbers. Choose:
//         Validate -> stitch all ticked wells with these settings
//         Flip X   -> mirror left-right, show the test well again
//         Flip Y   -> mirror top-bottom, show the test well again
//   Cancel at any step stops the macro. Nothing is saved before Validate.
//
// INPUTS
//   - TIFF tiles named <PLATE>_<WELL>f<FIELD>d<CHANNEL>.tif
//       e.g. MFGTMP_261130150001_B02f05d1.tif = well B02, field 5, channel 1
//   - Positions file: FieldID, X, Y in microns, one line per field.
//       Any extension (.txt, .csv...). Header line allowed.
//       Columns separated by tab or semicolon: decimal dot OR comma.
//       Columns separated by comma or space: decimal dot only.
//       Extra columns after Y are ignored. If a field ID is repeated
//       (e.g. one block per well), its first position is used.
//       IDs may start at 0 or 1: the shift to the image numbering
//       (f00...) is detected and can be overridden.
//
// OUTPUTS (in the output folder)
//   <PLATE>_<WELL>_stitched.tif           all channels, grey, calibrated in microns
//                                         (opens one channel at a time; use the
//                                         channel slider to switch)
//   <PLATE>_<WELL>_stitched_preview.jpg   small grey preview, channels side by
//                                         side (d0 | d1 | ...), display only
//   stitching_log.txt                     one entry added per run
//
// NOTES
//   - Tiles are placed edge to edge (no overlap, no blending).
//   - Pixel values are kept as acquired (no flat-field correction here).
//   - The pixel size comes from the field spacing; it is cross-checked
//     against the tile's own calibration to catch overlapping scans.
//   - All wells are assumed to use the same field layout.
//   - Remembered choices are saved in Fiji's preferences straight away.
//   - Macro-language reminders for whoever edits this file:
//       * no brackets around text comparisons: store the value first;
//       * split(text, ",") keeps empty pieces, split(text, ",,") does not;
//       * avoid "=" in image titles (it confuses run() options).
// =====================================================================

// ---------------- SETTINGS (edit here) ----------------
var PREVIEW_SCALE = 0.25;  // preview size relative to the full image
var SAVE_PREVIEW  = true;  // also save a small JPEG preview per well
var LABEL_FIELDS  = true;  // tile borders + field numbers on the test preview
// --------------------------------------------------------

// Values shared with the helper functions at the bottom (do not edit)
var tiffDir = "";
var plate = "";
var ext = ".tif";
var fieldDigits = 2;
var fieldOffset = 0;      // position ID that corresponds to image field f00
var ids = newArray(0);
var xs = newArray(0);
var ys = newArray(0);
var minX = 0;
var minY = 0;
var stepX = 1;
var stepY = 1;
var nCols = 1;
var nRows = 1;
var tileW = 0;
var tileH = 0;
var bits = 16;
var pixelUm = 1;
var chans = newArray(0);

requires("1.53d");
startTime = getTime();
VALIDATE = "Validate - stitch the ticked wells";
FLIPX    = "Flip X (mirror left-right) and show again";
FLIPY    = "Flip Y (mirror top-bottom) and show again";

// =====================================================================
// STEP 1 - choose the files
// =====================================================================
tiffDir = getPref("tiffDir", "");
posFile = getPref("posFile", "");
outDir  = getPref("outDir", "");
prefX   = getPref("flipX", "0");            // last validated values
prefY   = getPref("flipY", "1");            // (CX7 default: FLIP_Y = true)
flipX   = (prefX == "1");
flipY   = (prefY == "1");

Dialog.create("CX7 stitching - step 1 of 3: files");
Dialog.addMessage("Choose the tiles, the positions file and where to save the results.\nYour last choices are remembered.");
Dialog.addDirectory("Tile folder (TIFF)", tiffDir);
Dialog.addFile("Positions file", posFile);
Dialog.addDirectory("Output folder", outDir);
Dialog.show();
tiffDir = withSlash(Dialog.getString());
posFile = Dialog.getString();
outDir  = withSlash(Dialog.getString());

if (!File.isDirectory(tiffDir)) exit("Tile folder not found:\n" + tiffDir);
if (!File.exists(posFile))      exit("Positions file not found:\n" + posFile);
if (outDir == tiffDir)          exit("Please choose an output folder different from the tile folder.");
if (!File.isDirectory(outDir))  File.makeDirectory(outDir);
if (!File.isDirectory(outDir))  exit("Could not create the output folder:\n" + outDir);
setPref("tiffDir", tiffDir);
setPref("posFile", posFile);
setPref("outDir", outDir);

// =====================================================================
// STEP 2 - read the positions and detect wells, fields and channels
// =====================================================================
// ---- 2a. Positions file ----
// Column separator detected from the file: tab, then semicolon, otherwise
// comma or space. With tab or semicolon, decimal commas (3066,88) are
// accepted and read as 3066.88.
text = replace(File.openAsString(posFile), "\r", "");
text = replace(text, fromCharCode(65279), "");   // invisible marker some programs put at the start
text = replace(text, "\"", "");                 // quotes around values ("3066.88")
lines = split(text, "\n");
if (indexOf(text, "\t") >= 0)     { sep = "\t"; sepName = "tab"; }
else if (indexOf(text, ";") >= 0) { sep = ";";  sepName = "semicolon"; }
else                              { sep = ", "; sepName = "comma/space"; }
extraCols = 0;
commaDecimals = 0;
badLines = 0;
textLines = 0;
repeated = 0;
idSet = ",";
for (i = 0; i < lines.length; i++) {
    parts = split(lines[i], sep);
    if (parts.length < 3) continue;
    if (sep != ", ") {
        for (j = 0; j < 3; j++) {
            if (indexOf(parts[j], ",") >= 0) { parts[j] = replace(parts[j], ",", "."); commaDecimals++; }
        }
    }
    if (isNaN(parseFloat(parts[0]))) { textLines++; continue; }   // header line
    id = round(parseFloat(parts[0]));
    px = parseFloat(parts[1]);
    py = parseFloat(parts[2]);
    if (isNaN(px) || isNaN(py)) { badLines++; continue; }
    if (parts.length > 3) extraCols++;
    if (indexOf(idSet, "," + id + ",") >= 0) { repeated++; continue; }   // field listed again (e.g. once per well)
    idSet = idSet + id + ",";
    ids = Array.concat(ids, id);
    xs  = Array.concat(xs,  px);
    ys  = Array.concat(ys,  py);
}
nFields = ids.length;
posInfo = sepName + "-separated";
if (commaDecimals > 0) posInfo = posInfo + ", decimal commas read as dots";
if (nFields == 0) exit("No positions found in:\n" + posFile + "\n \nExpected one line per field: FieldID, X, Y");
Array.getStatistics(xs, x0, x1);
Array.getStatistics(ys, y0, y1);
minX = x0; minY = y0;
stepX = smallestStep(xs);
stepY = smallestStep(ys);
nCols = round((x1 - x0) / stepX) + 1;
nRows = round((y1 - y0) / stepY) + 1;

// ---- 2b. Tile names ----
// <anything>_<well letter + 2 digits>f<field digits>d<channel digits>.tif(f)
RX = "(?i)(.+)_([A-Z][0-9]{2})f([0-9]+)d([0-9]+)\\.tiff?";
files = getFileList(tiffDir);
plates = newArray(0);
wells = newArray(0);
tileWell = newArray(files.length);     // created at full size once (fast on full plates)
fieldSet = ",";
nTiles = 0;
nOther = 0;
for (i = 0; i < files.length; i++) {
    n = files[i];
    if (!matches(n, RX)) { if (!endsWith(n, "/")) nOther++; continue; }
    p = replace(n, RX, "$1");
    w = replace(n, RX, "$2");
    f = replace(n, RX, "$3");
    c = replace(n, RX, "$4");
    if (nTiles == 0) {
        example = n; exWell = w; exField = f; exChan = c;
        fieldDigits = lengthOf(f);
        ext = substring(n, lastIndexOf(n, "."));
    }
    if (!contains(plates, p)) plates = Array.concat(plates, p);
    if (!contains(wells, w))  wells  = Array.concat(wells, w);
    if (!contains(chans, c))  chans  = Array.concat(chans, c);
    fv = parseInt(f);
    if (indexOf(fieldSet, "," + fv + ",") < 0) fieldSet = fieldSet + fv + ",";
    tileWell[nTiles] = w;
    nTiles++;
}
if (nTiles == 0) exit("No tiles recognised in:\n" + tiffDir + "\n \nExpected names like MFGTMP_261130150001_B02f05d1.tif");
if (plates.length > 1) exit("Several plates found in the tile folder:\n" + String.join(plates) + "\n \nPlease use one folder per plate.");
plate = plates[0];
Array.sort(wells);
Array.sort(chans);

// ---- 2c. Checks ----
tilesPerWell = newArray(wells.length);
for (t = 0; t < nTiles; t++) {
    for (w = 0; w < wells.length; w++) {
        if (tileWell[t] == wells[w]) { tilesPerWell[w] = tilesPerWell[w] + 1; break; }
    }
}
expected = nFields * chans.length;
incomplete = "";
for (w = 0; w < wells.length; w++)
    if (tilesPerWell[w] != expected) incomplete = incomplete + wells[w] + " (" + tilesPerWell[w] + ")  ";

// Field numbering: the positions file may count from 1 while the images
// start at f00. The shift is detected by comparing the lowest numbers.
imaged = split(fieldSet, ",,");          // ",," = no empty pieces
imgMin = 1e9;
for (k = 0; k < imaged.length; k++) imgMin = minOf(imgMin, parseInt(imaged[k]));
Array.getStatistics(ids, posMin);
fieldOffset = posMin - imgMin;            // position ID minus image field number
detectedOffset = fieldOffset;
mismatch = fieldMismatch(fieldOffset, fieldSet);

existing = 0;
outFiles = getFileList(outDir);
for (i = 0; i < outFiles.length; i++) if (endsWith(outFiles[i], "_stitched.tif")) existing++;

// Tile size and pixel size, from the first tile
setBatchMode(true);
open(tiffDir + example);
tileW = getWidth(); tileH = getHeight(); bits = bitDepth();
getPixelSize(unit, pw, ph);
close();
setBatchMode(false);
if (nCols > 1) pixelUm = stepX / tileW;     // valid only if tiles touch edge to edge
else           pixelUm = stepY / tileH;

// Cross-check with the pixel size stored in the tile (if any). A clear
// difference means overlap between fields, or positions in other units.
u = toLowerCase(unit);
um1 = fromCharCode(181) + "m";                // the two ways of writing "µm"
um2 = fromCharCode(956) + "m";
tileUm = NaN;
if (startsWith(u, "micro") || u == "um" || u == um1 || u == um2) tileUm = pw;
else if (u == "nm") tileUm = pw / 1000;
else if (u == "mm") tileUm = pw * 1000;
calibText = "not stored in the tile";
calibWarn = "";
if (!isNaN(tileUm)) {
    calibText = "tile says " + d2s(tileUm, 4) + " micron";
    if (abs(pixelUm / tileUm - 1) > 0.02)
        calibWarn = "- Pixel size from the field spacing (" + d2s(pixelUm, 4) + ") differs from the tile's own\n"
                  + "   calibration (" + d2s(tileUm, 4) + " micron). The scan may have OVERLAP between fields:\n"
                  + "   this macro places tiles edge to edge, so the result would be wrong.\n";
}

// Memory needed for one well while stitching (channels + merged copy)
wellGB = nCols * tileW * nRows * tileH * (bits / 8) * chans.length * 2 / 1e9;
maxGB  = parseFloat(call("ij.IJ.maxMemory")) / 1e9;

// ---- 2d. Show what was detected ----
chanText = "";
for (c = 0; c < chans.length; c++) chanText = chanText + "d" + chans[c] + "  ";
msg = "Plate:   " + plate + "\n"
    + "Tiles recognised:   " + nTiles + "   (" + nOther + " other files ignored)\n"
    + "Example:   " + example + "\n"
    + "      ->  well " + exWell + ",  field " + parseInt(exField) + ",  channel d" + exChan + "\n \n"
    + "Wells (" + wells.length + "):\n" + joinWrap(wells, 12) + "\n"
    + "Channels (" + chans.length + "):   " + chanText + "\n"
    + "Tiles per well expected:   " + expected + "   (" + nFields + " fields x " + chans.length + " channels)\n \n"
    + "Positions file:   " + nFields + " fields (" + posInfo + ")  ->  grid " + nCols + " columns x " + nRows + " rows\n"
    + numberingText(posMin, imgMin)
    + "Field spacing:   " + d2s(stepX, 2) + " x " + d2s(stepY, 2) + " micron\n"
    + "Tile:   " + tileW + " x " + tileH + " px, " + bits + "-bit   ->   pixel size " + d2s(pixelUm, 4) + " micron (" + calibText + ")\n"
    + "Memory:   about " + d2s(wellGB, 1) + " GB per well while stitching (Fiji may use " + d2s(maxGB, 1) + " GB)\n";
warn = "";
if (extraCols > 0) {
    if (sep == ", ") warn = warn + "- Some lines of the positions file have more than 3 values.\n   If numbers use decimal commas (3066,88), separate the columns with tabs\n   or semicolons, or use decimal dots.\n";
    else             warn = warn + "- The positions file has more than 3 columns: only the first three\n   (FieldID, X, Y) were used.\n";
}
if (textLines > 1)       warn = warn + "- " + textLines + " text lines were skipped in the positions file (only one header line\n   is expected). Check the file: a field may have been lost.\n";
if (badLines > 0)        warn = warn + "- " + badLines + " line(s) of the positions file could not be read and were skipped.\n";
if (repeated > 0)        warn = warn + "- " + repeated + " repeated field ID(s) in the positions file (e.g. one block per well):\n   only the first position of each field was used.\n";
if (nCols * nRows > 4 * nFields) warn = warn + "- The grid (" + nCols + " x " + nRows + ") is much larger than the number of fields (" + nFields + "):\n   the positions are probably misread. Do NOT continue before checking the file.\n";
else if (nCols * nRows != nFields) warn = warn + "- The positions do not fill a full rectangle (" + nCols + " x " + nRows + " = " + (nCols * nRows) + ", " + nFields + " fields).\n";
warn = warn + calibWarn;
if (wellGB > 0.5 * maxGB) warn = warn + "- One well needs about " + d2s(wellGB, 1) + " GB but Fiji may only use " + d2s(maxGB, 1) + " GB.\n   Raise it in Edit > Options > Memory & Threads (then restart Fiji).\n";
if (mismatch != "")      warn = warn + mismatch + "   (check the field numbering below)\n";
if (incomplete != "")    warn = warn + "- Wells with an unexpected number of tiles:  " + incomplete + "\n";
if (existing > 0)        warn = warn + "- The output folder already holds " + existing + " stitched image(s); same names will be overwritten.\n";
if (warn == "") warn = "None.\n";

Dialog.create("CX7 stitching - step 2 of 3: check what was detected");
Dialog.addMessage(msg);
Dialog.addMessage("Warnings:\n" + warn);
Dialog.addMessage("Wells to stitch (untick to skip):");
gridCols = minOf(12, wells.length);
gridRows = floor((wells.length - 1) / 12) + 1;
ticks = newArray(wells.length);
Array.fill(ticks, true);
Dialog.addCheckboxGroup(gridRows, gridCols, wells, ticks);
Dialog.addChoice("Test well (choose one with tissue):", wells, wells[0]);
Dialog.addNumber("Position ID of field f00:", fieldOffset, 0, 4, "(detected: " + detectedOffset + ")");
Dialog.show();
selected = newArray(0);
for (w = 0; w < wells.length; w++) if (Dialog.getCheckbox()) selected = Array.concat(selected, wells[w]);
testWell = Dialog.getChoice();
typedOffset = Dialog.getNumber();
if (selected.length == 0) exit("No well ticked: nothing to do.");
if (isNaN(typedOffset)) exit("'Position ID of field f00' must be a whole number (detected: " + detectedOffset + ").");
fieldOffset = round(typedOffset);
if (fieldOffset != detectedOffset) {
    m = fieldMismatch(fieldOffset, fieldSet);
    if (m != "") showMessageWithCancel("CX7 stitching - field numbering",
        "With position ID " + fieldOffset + " = f00, some fields do not match:\n \n" + m + " \nContinue anyway?");
}

// =====================================================================
// STEP 3 - orientation check on the test well
// =====================================================================
choice = "";
while (choice != VALIDATE) {
    showStatus("Stitching test well " + testWell + "...");
    setBatchMode(true);
    missing = stitchWell(testWell, flipX, flipY);
    fullID = getImageID();
    prevID = makePreview(fullID, "TEST " + testWell + " - channel d" + chans[0] + " - FLIP X " + tf(flipX) + " - FLIP Y " + tf(flipY), false);
    if (LABEL_FIELDS) drawFieldLabels(prevID, flipX, flipY);
    selectImage(fullID); close();
    selectImage(prevID);
    setBatchMode(false);                          // shows the preview

    Dialog.createNonBlocking("CX7 stitching - step 3 of 3: check orientation");
    Dialog.addMessage("Test well " + testWell + "   (" + missing + " missing tile(s))\n"
        + "Current settings:   FLIP_X = " + tf(flipX) + "     FLIP_Y = " + tf(flipY) + "\n \n"
        + "The preview shows channel d" + chans[0] + " only (the orientation is the same for all channels).\n"
        + "Tissue should look continuous across tile borders.\n"
        + "Rows in the wrong order -> Flip Y.   Columns in the wrong order -> Flip X.\n"
        + "You can zoom into the preview before choosing.");
    Dialog.addRadioButtonGroup("Action:", newArray(VALIDATE, FLIPX, FLIPY), 3, 1, VALIDATE);
    Dialog.show();
    choice = Dialog.getRadioButton();
    if (isOpen(prevID)) { selectImage(prevID); close(); }
    if (choice == FLIPX) { if (flipX) flipX = false; else flipX = true; }
    if (choice == FLIPY) { if (flipY) flipY = false; else flipY = true; }
}
setPref("flipX", flipX);
setPref("flipY", flipY);

// =====================================================================
// STEP 4 - stitch all ticked wells
// =====================================================================
setBatchMode(true);
report = "";
for (w = 0; w < selected.length; w++) {
    well = selected[w];
    showStatus("Stitching well " + well + " (" + (w + 1) + " of " + selected.length + ")");
    showProgress(w, selected.length);
    missing = stitchWell(well, flipX, flipY);
    fullID = getImageID();
    saveAs("Tiff", outDir + plate + "_" + well + "_stitched.tif");
    if (SAVE_PREVIEW) {
        prevID = makePreview(fullID, "preview", true);
        saveAs("Jpeg", outDir + plate + "_" + well + "_stitched_preview.jpg");
        close();
    }
    selectImage(fullID); close();
    report = report + "   " + well + ": " + missing + " missing tile(s)\n";
}
setBatchMode(false);
showProgress(1);

// ---- Log (appended, so earlier runs are kept) ----
getDateAndTime(yr, mo, dw, dm, hr, mi, se, ms);
minutes = (getTime() - startTime) / 60000;
entry = "\n==== CX7 stitching  " + yr + "-" + IJ.pad(mo + 1, 2) + "-" + IJ.pad(dm, 2) + " " + IJ.pad(hr, 2) + ":" + IJ.pad(mi, 2) + " ====\n"
      + "Plate:      " + plate + "\n"
      + "Tiles:      " + tiffDir + "\n"
      + "Positions:  " + posFile + "\n"
      + "Grid:       " + nCols + " columns x " + nRows + " rows, tile " + tileW + " x " + tileH + " px\n"
      + "Pixel size: " + d2s(pixelUm, 4) + " micron\n"
      + "Channels:   " + chanText + "\n"
      + "Field numbering: position ID " + fieldOffset + " = f00 (detected: " + detectedOffset + ")\n"
      + "FLIP_X = " + tf(flipX) + ", FLIP_Y = " + tf(flipY) + "  (validated on well " + testWell + ")\n"
      + "Time:       " + d2s(minutes, 1) + " min\n"
      + report;
File.append(entry, outDir + "stitching_log.txt");
showMessage("CX7 stitching - done", selected.length + " well(s) stitched in " + d2s(minutes, 1) + " min.\n \nSee stitching_log.txt in:\n" + outDir);


// =====================================================================
// HELPER FUNCTIONS
// =====================================================================

// Builds the stitched image of one well (all channels). Leaves it as the
// active image and returns the number of missing tiles.
function stitchWell(well, fx, fy) {
    missingTiles = 0;
    merge = "";
    for (c = 0; c < chans.length; c++) {
        newImage("CX7tmp_d" + chans[c], bits + "-bit black", nCols * tileW, nRows * tileH, 1);
        canvas = getImageID();
        for (k = 0; k < ids.length; k++) {
            name = tileName(well, ids[k], chans[c]);
            if (!File.exists(tiffDir + name)) { missingTiles++; continue; }
            open(tiffDir + name);
            run("Select All"); run("Copy"); close();
            selectImage(canvas);
            makeRectangle(colOf(k, fx) * tileW, rowOf(k, fy) * tileH, tileW, tileH);
            run("Paste");
            run("Select None");
        }
        merge = merge + "c" + (c + 1) + "=[CX7tmp_d" + chans[c] + "] ";
    }
    if (chans.length > 1) {
        run("Merge Channels...", merge + "create");
        for (ch = 1; ch <= chans.length; ch++) { Stack.setChannel(ch); run("Grays"); }
        Stack.setChannel(1);
        Stack.setDisplayMode("grayscale");          // one channel at a time, slider to switch
    } else {
        run("Grays");
    }
    run("Set Scale...", "distance=1 known=" + pixelUm + " unit=micron");
    return missingTiles;
}

// Small grey preview, each channel with its own auto-contrast (display only:
// the stitched image's pixel values are not changed).
//   allChannels = true  -> channels side by side (d0 | d1 | d2 ...)
//   allChannels = false -> first channel only (used for the orientation test)
// Returns the ID of the new 8-bit image.
function makePreview(srcID, title, allChannels) {
    selectImage(srcID);
    getDimensions(wd, ht, nc, nz, nt);
    nShow = 1;
    if (allChannels) nShow = nc;
    combined = "";
    for (ch = 1; ch <= nShow; ch++) {
        selectImage(srcID);
        if (nc > 1) run("Duplicate...", "title=prev_full duplicate channels=" + ch);
        else        run("Duplicate...", "title=prev_full");
        fullCopy = getImageID();
        run("Grays");
        run("Enhance Contrast", "saturated=0.35");
        setOption("ScaleConversions", true);        // 8-bit using this channel's contrast
        run("8-bit");
        run("Scale...", "x=" + PREVIEW_SCALE + " y=" + PREVIEW_SCALE + " interpolation=Bilinear average create title=prev_ch" + ch);
        part = getTitle();
        selectImage(fullCopy); close();
        if (combined == "") combined = part;
        else {
            run("Combine...", "stack1=[" + combined + "] stack2=[" + part + "]");   // side by side
            rename("prev_combined" + ch);
            combined = getTitle();
        }
    }
    selectImage(combined);
    rename(title);
    return getImageID();
}

// Tile borders (cyan) and field numbers (yellow) drawn as an overlay.
function drawFieldLabels(imgID, fx, fy) {
    selectImage(imgID);
    tw = tileW * PREVIEW_SCALE;
    th = tileH * PREVIEW_SCALE;
    fs = maxOf(10, round(tw / 6));
    setFont("SansSerif", fs, "bold antialiased");
    for (k = 0; k < ids.length; k++) {
        x = colOf(k, fx) * tw;
        y = rowOf(k, fy) * th;
        setColor("cyan");   Overlay.drawRect(x, y, tw, th);
        setColor("yellow"); Overlay.drawString("f" + IJ.pad(ids[k] - fieldOffset, fieldDigits), x + 4, y + fs + 2);
    }
    Overlay.show();
}

function colOf(k, fx) {                 // grid column of field number k
    col = round((xs[k] - minX) / stepX);
    if (fx) col = nCols - 1 - col;
    return col;
}
function rowOf(k, fy) {                 // grid row of field number k
    row = round((ys[k] - minY) / stepY);
    if (fy) row = nRows - 1 - row;
    return row;
}
function tileName(well, id, ch) {      // id = position ID; shifted to the image field number
    return plate + "_" + well + "f" + IJ.pad(id - fieldOffset, fieldDigits) + "d" + ch + ext;
}
function fieldMismatch(offset, imgSet) {  // "" if all fields match with this shift, else a description
    posSet = ",";
    noImage = "";
    for (k = 0; k < ids.length; k++) {
        f = ids[k] - offset;
        posSet = posSet + f + ",";
        if (indexOf(imgSet, "," + f + ",") < 0) noImage = noImage + ids[k] + " ";
    }
    noPos = "";
    img = split(imgSet, ",,");             // ",," = no empty pieces
    for (k = 0; k < img.length; k++)
        if (indexOf(posSet, "," + img[k] + ",") < 0) noPos = noPos + "f" + img[k] + " ";
    s = "";
    if (noImage != "") s = s + "- Position IDs with no matching image:  " + noImage + "\n";
    if (noPos != "")   s = s + "- Image fields with no matching position (ignored):  " + noPos + "\n";
    return s;
}
function numberingText(pMin, iMin) {
    if (fieldOffset == 0) return "Field numbering:   positions and images both start at " + pMin + "  (no shift)\n";
    return "Field numbering:   positions start at " + pMin + ", images at f" + IJ.pad(iMin, fieldDigits)
         + "  ->  position ID " + fieldOffset + " = f00\n";
}
function smallestStep(a) {             // spacing between neighbouring fields
    b = Array.copy(a);
    Array.sort(b);
    s = 1e30;
    for (j = 1; j < b.length; j++) {
        d = b[j] - b[j - 1];
        if (d > 1 && d < s) s = d;
    }
    if (s == 1e30) s = 1;              // only one row or column
    return s;
}
function contains(arr, v) {
    for (j = 0; j < arr.length; j++) if (arr[j] == v) return true;
    return false;
}
function joinWrap(arr, perLine) {      // "A01, A02, ..." with a line break every perLine
    s = "";
    for (j = 0; j < arr.length; j++) {
        s = s + arr[j];
        if (j < arr.length - 1) { if ((j + 1) % perLine == 0) s = s + "\n"; else s = s + ", "; }
    }
    return s;
}
function withSlash(d) {
    if (d == "") return d;
    if (!endsWith(d, "/") && !endsWith(d, "\\")) d = d + File.separator;
    return d;
}
function tf(b) { if (b) return "true"; return "false"; }
function getPref(key, def) { return call("ij.Prefs.get", "cx7stitch." + key, def); }
function setPref(key, val) {          // stored and written to disk straight away
    call("ij.Prefs.set", "cx7stitch." + key, "" + val);
    call("ij.Prefs.savePreferences");
}
