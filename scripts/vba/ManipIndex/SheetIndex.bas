Attribute VB_Name = "SheetIndex"
'==============================================================================
' SheetIndex  -  builds a clickable "Index" sheet in the active workbook
'------------------------------------------------------------------------------
' How it works
'   * One column per TAB COLOUR, in the order the colours first appear
'     in the tab bar (left to right). Uncoloured tabs form a "No colour" column.
'   * Under each header: one hyperlink per sheet, named after the sheet,
'     in tab order.
'   * Hidden sheets are skipped. Chart sheets are skipped (Excel cannot link
'     to them).
'   * Every indexed sheet gets a small "<< Index" button that links back.
'     It sits in row 1, just right of the sheet's last used column, so it
'     never covers data. Rebuilding replaces (and re-positions) it.
'   * Re-running deletes the old Index sheet and rebuilds it. Header titles you
'     typed yourself (e.g. "BLOOD" instead of "Group 3") are remembered and
'     re-used, matched by the header's fill colour.
'
' Entry point:  BuildSheetIndex
'==============================================================================
Option Explicit

Private Const INDEX_NAME As String = "index"          ' name of the index sheet
Private Const BUTTON_NAME As String = "BackToIndex"   ' name of the button shape
Private Const BUTTON_TEXT As String = "<< Index"      ' text on the button
Private Const INDEX_TITLE As String = "Study - Links" ' text written in cell A1
Private Const HEADER_ROW As Long = 3                  ' row of the group headers
Private Const NO_COLOUR As String = "none"            ' key for uncoloured tabs
Private Const LINK_COL_WIDTH As Double = 30
Private Const GAP_COL_WIDTH As Double = 3

Public Sub BuildSheetIndex()
    Dim wb As Workbook
    Dim oldIdx As Worksheet, idx As Worksheet, ws As Worksheet
    Dim oldKeys() As String, oldTitles() As String, nOld As Long
    Dim gKeys() As String, gColour() As Long, gSheets() As Collection
    Dim nGroups As Long, nSheets As Long
    Dim c As Range, cell As Range
    Dim key As String, title As String
    Dim g As Long, i As Long, r As Long, col As Long
    Dim nm As Variant
    Dim nFailed As Long

    '--- 0. Checks -----------------------------------------------------------
    Set wb = ActiveWorkbook
    If wb Is Nothing Then
        MsgBox "Open a workbook first.", vbExclamation: Exit Sub
    End If
    If wb.IsAddin Then
        MsgBox "Select the study workbook first, then run the macro.", vbExclamation: Exit Sub
    End If
    If wb.ProtectStructure Then
        MsgBox "This workbook's structure is protected." & vbLf & _
               "Unprotect it (Review > Protect Workbook) and run again.", vbExclamation
        Exit Sub
    End If

    On Error GoTo Fail
    Application.ScreenUpdating = False

    '--- 1. Remember titles from an existing index -------------------------
    On Error Resume Next
    Set oldIdx = wb.Worksheets(INDEX_NAME)
    On Error GoTo Fail
    If Not oldIdx Is Nothing Then
        For Each c In oldIdx.Range(oldIdx.Cells(HEADER_ROW, 1), _
                oldIdx.Cells(HEADER_ROW, oldIdx.Columns.Count).End(xlToLeft))
            If Len(CStr(c.Value)) > 0 Then
                nOld = nOld + 1
                ReDim Preserve oldKeys(1 To nOld)
                ReDim Preserve oldTitles(1 To nOld)
                oldKeys(nOld) = CellColourKey(c)
                oldTitles(nOld) = CStr(c.Value)
            End If
        Next c
    End If

    '--- 2. Group the visible sheets by tab colour --------------------------
    For Each ws In wb.Worksheets
        If StrComp(ws.Name, INDEX_NAME, vbTextCompare) <> 0 _
           And ws.Visible = xlSheetVisible Then
            key = TabColourKey(ws)
            g = FindKey(gKeys, nGroups, key)
            If g = 0 Then
                nGroups = nGroups + 1
                ReDim Preserve gKeys(1 To nGroups)
                ReDim Preserve gColour(1 To nGroups)
                ReDim Preserve gSheets(1 To nGroups)
                gKeys(nGroups) = key
                If key <> NO_COLOUR Then gColour(nGroups) = ws.Tab.Color
                Set gSheets(nGroups) = New Collection
                g = nGroups
            End If
            gSheets(g).Add ws.Name
            nSheets = nSheets + 1
            If Not AddBackButton(ws) Then nFailed = nFailed + 1
        End If
    Next ws

    If nGroups = 0 Then
        Application.ScreenUpdating = True
        MsgBox "No visible sheets to index.", vbInformation: Exit Sub
    End If

    '--- 3. Replace the old index with a fresh one -------------------------
    Set idx = wb.Worksheets.Add(Before:=wb.Sheets(1))   ' add first, so we never
    If Not oldIdx Is Nothing Then                        ' delete the last visible sheet
        Application.DisplayAlerts = False
        oldIdx.Delete
        Application.DisplayAlerts = True
    End If
    idx.Name = INDEX_NAME

    '--- 4. Write title, headers and links ---------------------------------
    With idx.Range("A1")
        .Value = INDEX_TITLE
        .Font.Bold = True
        .Font.Size = 12
    End With

    col = 1
    For g = 1 To nGroups
        ' header title: remembered one if any, otherwise a generic one
        title = ""
        For i = 1 To nOld
            If oldKeys(i) = gKeys(g) Then title = oldTitles(i): Exit For
        Next i
        If Len(title) = 0 Then
            If gKeys(g) = NO_COLOUR Then title = "No colour" Else title = "Group " & g
        End If

        With idx.Cells(HEADER_ROW, col)
            .Value = title
            .Font.Bold = True
            If gKeys(g) <> NO_COLOUR Then .Interior.Color = gColour(g)
            .BorderAround xlContinuous, xlThin
        End With

        r = HEADER_ROW + 1
        For Each nm In gSheets(g)
            Set cell = idx.Cells(r, col)
            cell.NumberFormat = "@"   ' keep names like "2024" or "01" as text
            idx.Hyperlinks.Add Anchor:=cell, Address:="", _
                SubAddress:=SheetRef(CStr(nm)), TextToDisplay:=CStr(nm)
            r = r + 1
        Next nm

        idx.Columns(col).ColumnWidth = LINK_COL_WIDTH
        idx.Columns(col + 1).ColumnWidth = GAP_COL_WIDTH
        col = col + 2
    Next g

    idx.Activate
    idx.Range("A1").Select
    Application.ScreenUpdating = True
    MsgBox "Index built: " & nSheets & " sheets in " & nGroups & " groups." & vbLf & _
           IIf(nFailed > 0, nFailed & " sheet(s) are protected and got no back button." & vbLf, "") & _
           "Tip: rename the headers in row " & HEADER_ROW & _
           " - your names are kept the next time you rebuild.", vbInformation
    Exit Sub

Fail:
    Application.DisplayAlerts = True
    Application.ScreenUpdating = True
    MsgBox "The index could not be built:" & vbLf & Err.Description, vbCritical
End Sub

'--- Helpers ------------------------------------------------------------------

' Put a "<< Index" button on ws (replacing an old one). Returns False if the
' sheet is protected or the button could not be added.
Private Function AddBackButton(ByVal ws As Worksheet) As Boolean
    Dim shp As Shape
    Dim lastCol As Long

    If ws.ProtectContents Or ws.ProtectDrawingObjects Then Exit Function
    On Error GoTo Done

    On Error Resume Next
    ws.Shapes(BUTTON_NAME).Delete           ' remove the previous button, if any
    On Error GoTo Done

    With ws.UsedRange
        lastCol = .Column + .Columns.Count - 1
    End With
    If lastCol >= ws.Columns.Count Then lastCol = ws.Columns.Count - 1

    Set shp = ws.Shapes.AddShape(msoShapeRoundedRectangle, _
        ws.Cells(1, lastCol + 1).Left + 6, ws.Cells(1, 1).Top + 2, 80, 20)
    With shp
        .Name = BUTTON_NAME
        .Placement = xlMove                  ' moves with cells, never resizes
        .TextFrame2.TextRange.Text = BUTTON_TEXT
        .TextFrame2.TextRange.Font.Size = 10
        .TextFrame2.TextRange.Font.Bold = msoTrue
    End With
    ws.Hyperlinks.Add Anchor:=shp, Address:="", SubAddress:=SheetRef(INDEX_NAME), _
        ScreenTip:="Back to the index"
    AddBackButton = True
Done:
End Function

' Link target for a sheet, e.g. 'Plasma Cr (D8)'!A1  (apostrophes doubled)
Private Function SheetRef(ByVal sheetName As String) As String
    SheetRef = "'" & Replace(sheetName, "'", "''") & "'!A1"
End Function

Private Function TabColourKey(ByVal ws As Worksheet) As String
    If ws.Tab.ColorIndex = xlColorIndexNone Then
        TabColourKey = NO_COLOUR
    Else
        TabColourKey = CStr(ws.Tab.Color)
    End If
End Function

Private Function CellColourKey(ByVal c As Range) As String
    If c.Interior.ColorIndex = xlColorIndexNone Then
        CellColourKey = NO_COLOUR
    Else
        CellColourKey = CStr(c.Interior.Color)
    End If
End Function

' Position of key in keys(1..n), or 0 if absent
Private Function FindKey(keys() As String, ByVal n As Long, ByVal key As String) As Long
    Dim i As Long
    For i = 1 To n
        If keys(i) = key Then FindKey = i: Exit Function
    Next i
End Function
