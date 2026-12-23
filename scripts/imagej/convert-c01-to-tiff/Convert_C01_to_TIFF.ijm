// Convert_C01_to_TIFF.ijm
// Converts Cellomics CX7 .C01 images to TIFF, one file at a time.
// - Original .C01 files are never modified.
// - Output keeps the same name: B02f00d0.C01 -> B02f00d0.tif
// - Files already converted are skipped, so the macro can be rerun safely
//   (for example after an interruption).
// - Pixel values are kept as acquired (no rescaling).

input  = getDirectory("Choose the folder containing the .C01 files");
output = getDirectory("Choose an EMPTY folder for the TIFF copies");

if (input == output) exit("Input and output folders must be different.");

setBatchMode(true);   // work in the background, without showing images
list = getFileList(input);
converted = 0;
skipped = 0;

for (i = 0; i < list.length; i++) {
    name = list[i];
    if (!endsWith(name, ".C01")) continue;              // ignore .mdb, .log, etc.

    outName = replace(name, ".C01", ".tif");
    if (File.exists(output + outName)) { skipped++; continue; }

    showProgress(i, list.length);
    showStatus("Converting " + name);

    run("Bio-Formats", "open=[" + input + name + "] color_mode=Default open_files view=Hyperstack stack_order=XYCZT");
    saveAs("Tiff", output + outName);
    close("*");                                          // free memory
    converted++;
}

setBatchMode(false);
showMessage("Done", converted + " files converted, " + skipped + " already existed and were skipped.");
