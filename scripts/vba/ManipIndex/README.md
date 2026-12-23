# Sheet Index macro

Builds a clickable **`index`** sheet at the front of an Excel workbook, with links to all of its sheets grouped by **tab colour**. Every sheet also gets a **`<< Index`** button that takes you back to the index.

| File | What it is |
|---|---|
| `SheetIndex.bas` | The macro. You import it into Excel (see setup). |
| `README.md` | This guide. |

---

## 1. Preparing a study file (each time)

1. **Colour the tabs by group.** Right-click a tab, choose *Tab Color*, and give all the Blood sheets one colour, all the Urine sheets another, and so on.
2. **Order the tabs** the way you want them listed. Columns follow the order in which each colour first appears in the tab bar, and links follow tab order.
3. Run the macro (see section 3).
4. **Rename the headers** in row 3 of `index` (for example change "Group 3" to "BLOOD"). Your names are remembered when you rebuild, as long as the tab colour stays the same.

Notes:
- Sheets with no tab colour go in a **"No colour"** column.
- Hidden sheets are left out, and so are chart sheets, because Excel cannot link to them.
- Rebuilding deletes the old `index` sheet and makes a new one, so **don't type notes on the `index` sheet**. Only the header titles are kept.
- The back button sits in row 1, just right of the last used column, so it never covers data. It's replaced and moved each time you rebuild.
- Protected sheets get a link on the index but no back button. The macro tells you how many were skipped.
- If the workbook structure is protected (*Review > Protect Workbook*), unprotect it first.

---

## 2. One-time setup: shared add-in (.xlam)

### A. Create the add-in (one person, once)
1. Open a **new blank workbook**.
2. Press **Alt + F11** to open the VBA editor. On a Mac, use *Tools > Macro > Visual Basic Editor*.
3. Choose **File > Import File…** and select `SheetIndex.bas`.
4. Close the editor. Choose **File > Save As** and pick the type **Excel Add-in (\*.xlam)**. Name it `SheetIndex.xlam`.
5. Put the `.xlam` in a **shared team folder**, such as a network drive or SharePoint/OneDrive synced folder.

### B. Install it (each colleague, once)
1. In Excel, go to **File > Options > Add-ins**. At the bottom, choose *Manage: Excel Add-ins* and click **Go…**. On a Mac, use *Tools > Excel Add-ins*.
2. Click **Browse…**, select `SheetIndex.xlam` from the shared folder, and make sure it's ticked.
3. **Add a button:** go to **File > Options > Quick Access Toolbar**. Under *Choose commands from*, pick **Macros**, select `BuildSheetIndex`, and click **Add**. Use *Modify* to choose an icon.
4. If Excel blocks the add-in, your IT may need to mark the shared folder as a *Trusted Location* (*File > Options > Trust Center*).

### Updating the add-in later
Edit the code in the `.xlam`, save it, and replace the file in the shared folder. Colleagues get the new version the next time they start Excel.

---

## 3. Running it
Open the study workbook, click the Quick Access Toolbar button (or press *Alt + F8* and choose `BuildSheetIndex`), and you're done.

The study file itself **stays a normal `.xlsx`**. The links and buttons are plain Excel features and work without the add-in, so colleagues without it can still use them.

## 4. Settings (top of the code)
| Setting | Default | Meaning |
|---|---|---|
| `INDEX_NAME` | `index` | Name of the index sheet |
| `INDEX_TITLE` | `Study - Links` | Text in cell A1 |
| `BUTTON_TEXT` | `<< Index` | Label on the back buttons |
| `HEADER_ROW` | `3` | Row of the group headers |
