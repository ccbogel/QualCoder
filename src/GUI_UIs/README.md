# Editing the interface files (.ui)

This folder holds the interface files of QualCoder, edited with Qt Designer or
Qt Creator. This guide explains how to change them by hand, the conventions they follow, and how to brief an AI
assistant so that new interfaces match the existing ones.

If you have not used Qt Designer or Qt Creator before, read section 10 first. It explains the
tools, the words used here, and one change step by step.

## 1. How the pieces fit

| What | Where |
| --- | --- |
| Designer file | `src/GUI_UIs/ui_<name>.ui` |
| Compiled file (generated, never edited by hand) | `src/qualcoder/GUI/ui_<name>.py` |
| Module that uses it | `src/qualcoder/<module>.py` |
| Shared ribbon and card code | `src/qualcoder/ribbon_bar.py` |

Layout lives in the `.ui`. Icons, signals and logic live in the module. A layout
change is made in the `.ui` and compiled, not written in Python, so that it can
still be adjusted in Qt Designer or Qt Creator later.

## 2. Changing an existing file

1. Open the `.ui` in Qt Designer or Qt Creator (Qt 6). In this guide, "Designer"
   means either of them.
2. Make the change. Keep every existing `objectName`, the modules look widgets
   up by name.
3. Save and compile.
   - All changed files, from the repository root. The script asks before each one.
     ```
     python rebuild_ui.py
     ```
   - One file.
     ```
     pyuic6 src/GUI_UIs/ui_<name>.ui -o src/qualcoder/GUI/ui_<name>.py
     ```
     Add `-x` if the existing compiled file ends with an `if __name__ == "__main__":` block.
   - On Windows, `tests/compile_ui_Windows.bat` compiles a whole folder and keeps a backup.
4. Look at the diff of the compiled file. It should show only your change.
   Keep the line endings the file already had (most compiled files use CRLF).
   The first lines of a compiled file hold the path and the pyuic version of
   whoever compiled it last, restoring the previous ones keeps the diff clean.
5. Run QualCoder and open the dialog. Check it with the three themes
   (original, dark, native), with a small and a large font (Settings, for
   example 10 and 18 pt), and in a narrow window.
6. Run the tests in `tests/` (`tests/test_ribbon_bar.py` covers the ribbon).

## 3. General conventions

- **Names.** New files are named `ui_dialog_<name>.ui`. Widgets keep the prefixes already
  in use (`pushButton_`, `checkBox_`, `comboBox_`, `lineEdit_`, `label_`,
  `tableWidget_`, `treeWidget_`, `splitter`). Several tool buttons are named
  `pushButton_*` for historical reasons, do not rename them.
- **Texts.** Visible strings are written in English. Tooltips are short.
- **Translations.** Do not edit the translation files (`.ts`, `.po`, `.qm`) with
  a layout change. They are updated separately once the change is merged.
- **Non-translatable values.** Dynamic properties used by the code (`role`,
  `card`) are added in Designer with the "+" button of the property editor and
  marked as not translatable (untick "translatable"). In the XML they read
  `<string notr="true">`.
- **Icons.** Icons are not stored in the `.ui`. The module sets them with
  qtawesome, for example `qta.icon('mdi6.play', options=[{'scale_factor': 1.4}])`.
  The `.ui` only sets `iconSize`.
- **Combo boxes.** The code must not depend on the visible text of an option,
  because it is translated. Store a key as item data and read `currentData()`.
- **Accessibility.** A button that shows only an icon has an `accessibleName`
  (or at least a tooltip). A label next to a field has that field as its buddy.
- **Tab order.** Keep the `<tabstops>` block and add new widgets to it in the
  order they are seen, left to right and top to bottom.
- **Scope.** Change only what the task needs. Do not reorder or reformat the
  rest of the file.

## 4. Ribbon bars

Each module has a bar at the top with titled groups. The bar is drawn in the
`.ui` with fixed positions, for a 12 pt font. When the dialog opens,
`RibbonBar` (in `ribbon_bar.py`) reads those positions and arranges the bar for
the font and the window width in use. The drawing in the `.ui` is the
description of the bar, the final geometry is computed at run time.

### 4.1 The bar

- A `QGroupBox` with an empty title and **no layout**.
- Minimum height 102, maximum height 102.
- Every widget of the bar is a direct child of that group box.

### 4.2 Grid for a 12 pt font

| Element | Geometry |
| --- | --- |
| First item of the bar | x = 8 |
| Rows of small items | y = 4, 30 and 56, height 24 |
| Large button | y = 4, height 76 |
| Gap between columns of a group | 2 to 4 px |
| Separator between groups | vertical `Line`, y = 6, width 12, height 92, placed 3 px after the last item of the group |
| First item after a separator | separator x + 15 |
| Group caption | y = 82, height 18, from the left to the right edge of its group |

### 4.3 What each widget means

| In the `.ui` | Meaning |
| --- | --- |
| `QToolButton`, style "text under icon", `iconSize` 28, `autoRaise` on | Large button. Uses the full height. Its text is split into two balanced lines, unless it already has a line break. |
| `QToolButton`, style "text beside icon", `iconSize` 18, `autoRaise` on | Small button in a row. Without text it is an icon-only button. |
| `QCheckBox`, `QRadioButton`, `QComboBox`, `QLineEdit`, `QSpinBox` | Row items. Fields keep roughly the width drawn. |
| `QPushButton` | Placed like a field. Its text is left to the module. |
| vertical `Line` | Separates two groups. Any name works, the files use `line_ribbon_N`. |
| `QLabel` named `label_group_<name>` | Caption of the group it sits in. Font 10 pt, centred. This prefix is the only name the code depends on. |
| any other `QLabel` | Plain text. On the same row as a widget and ending at most 3 px before it, it is the label of that widget and moves with it. |
| `QLabel`s after the last separator, with no caption | Status text. It uses the space left over and is hidden when there is none. |
| status `QLabel` with the dynamic property `role` = `status_title` | Title of the module, in a larger font that fills the height drawn for it. Hidden if it does not fit whole. |

The style of a button decides whether it is large or small, not its size.
The size of its icon comes from `iconSize` in the `.ui` and grows with the font.

### 4.4 What matters when drawing

Exact pixel widths do not matter. The code keeps the order, the rows and the
columns drawn in the `.ui` and recomputes the widths from the text and the
font, so a button drawn too wide or too narrow is fine. The structure does
matter.

- Widgets of the same column have exactly the same x.
- Widgets of the same row have the same y, on the grid above.
- Each widget sits between the separators of its group, and the caption sits
  inside its group.
- A label is attached to its field only on the same row and right next to it.
- Nothing overlaps.

### 4.5 What the code does at run time

- Scales the bar with the font.
- When the bar does not fit, small buttons lose their text from right to left
  (the text becomes the tooltip). After that, whole groups collapse into one
  button that opens the group in a panel below. Groups with a text field or a
  toggle button collapse last. The collapsed button shows the caption and the
  icon of the first button of the group.
- When the module hides a widget, the widgets below it in the same column move
  up, and the bar is arranged again.
- Applies the look of the bar for the theme in use (flat buttons, soft outline
  on fields, rounded check boxes).

Consequences for the module code.

- Show or hide bar widgets with `setVisible()`. Do not move or resize them.
- Do not rely on `parent()` of a bar widget, a collapsed group moves its
  widgets to its panel.
- Do not set a style sheet on the bar itself.

### 4.6 Connecting a bar in a module

```python
from .ribbon_bar import RibbonBar

# after setupUi(), the font style sheet and the icons
self.ribbon = RibbonBar(self.ui.groupBox)
```

Other containers with icon buttons can be passed as a second argument so they
get the same flat look, for example
`RibbonBar(self.ui.groupBox, (self.ui.groupBox_file_buttons,))`. Those small
icon bars keep the older convention, a group box without layout, 30 px high,
with 28 x 28 buttons every 30 px.

### 4.7 Common changes

- **Add a button to a group.** Copy a button of the same kind, give it a name,
  put it in a free row of a column (same x as the column), widen the caption to
  cover the group, add it to the tab order. If the group grows to the right,
  move the separator and everything after it by the same amount.
- **Add a group.** Add a separator 3 px after the previous group, the items
  from separator x + 15, and a `label_group_<name>` caption under them.
- **Swap a large and a small button.** Exchange geometry, `iconSize` and button
  style. Give the large one a text that reads well in two lines.
- **Move a button to another group.** Change its x and y to a free cell of the
  target group and close the gap it leaves.

Reference files: `ui_dialog_SQL.ui` (small), `ui_dialog_manage_files.ui`
(typical), `ui_dialog_code_text.ui` (bar plus small icon bars).

## 5. Below the bar

- The top-level layout of a module shown in the main window has margins 0, so
  the content lines up with the edges of the bar.
- The gap between the bar and the content is 6 px.
- Inner containers that only group widgets have margins 0.
- Panes that can be resized go in a `QSplitter`.

## 6. Cards

Settings and the word cloud options of Charts use cards instead of a bar.

- A card is a `QFrame` with the dynamic property `card` = `true`.
- Its title is a `QLabel` with `role` = `card_title`.
- In Settings, `role` = `page_title` is the title of a page, `about` is
  secondary text and `field` is a read-only value shown in a box.
- Field labels are left aligned with the card title.
- A check box with a long text has an empty text and a word-wrapping `QLabel`
  beside it that has the check box as its buddy. The check box carries the
  same text as `accessibleName`.
- The module applies the look with `card_rules(point_size)` from `ribbon_bar.py`.

## 7. Creating a new dialog

1. Start from the `.ui` of the most similar module and save it as
   `ui_dialog_<name>.ui`. Rename the top-level widget.
2. Draw the bar following section 4 and the content following section 5.
3. Fill in tooltips, accessible names, buddies and the tab order.
4. Compile it (section 2).
5. In the module, call `setupUi()`, set the font style sheet and the icons,
   connect the signals, then create the `RibbonBar`.
6. Check themes, font sizes and a narrow window (section 2, step 5).

## 8. Checklist before a pull request

- [ ] The change is in the `.ui` and the compiled file matches it.
- [ ] No `objectName` was renamed or removed.
- [ ] New strings are in English, dynamic properties are not translatable.
- [ ] No translation file was touched.
- [ ] Tab order, tooltips, accessible names and buddies are in place.
- [ ] Line endings of every file are unchanged.
- [ ] Checked in the three themes, at a small and a large font, and narrow.
- [ ] Tests pass. The pull request says on which systems it was tried.

## 9. Using an AI assistant

An assistant can edit these files well if it is given the rules and real
examples, and if its output is checked like any other change. The contribution
rules on AI use in `docs/CONTRIBUTING.md` apply, including the assistance level
in the pull request template.

### What to give it

- This file.
- `src/qualcoder/ribbon_bar.py`.
- The `.ui` to change with its compiled file and its module. For a new dialog,
  the three files of the most similar existing module as the model.
- A screenshot of the current dialog, if the request is about how it looks.
- The request in terms of what the person sees ("Mark speakers becomes the
  large button of the File group, Edit text goes above Undo edit").

### Prompt to adapt

```
You are editing Qt Designer files of QualCoder (PyQt6). Follow
src/GUI_UIs/README.md exactly, and use the attached files as the model.

Task: <what should change, as the user sees it>

Rules:
- Make the change in the .ui file and recompile it with pyuic6. Do not write
  layout code in Python.
- Keep every objectName, tooltip, combo item and the tabstops block. Add new
  widgets to the tab order.
- Ribbon bars: group box without layout, fixed positions on the 12 pt grid of
  section 4, captions named label_group_*, vertical Line between groups.
- New strings in English. Dynamic properties with notr="true". Do not touch
  translation files.
- Icons are set in the module with qtawesome (mdi6.*), not in the .ui.
- Smallest possible diff. No reformatting. Keep each file's line endings and
  the header lines of the compiled file.
- English one-line comments only.

Check before answering:
- The .ui is valid XML and the compiled file matches it.
- Start the dialog with QT_QPA_PLATFORM=offscreen, at 10, 12 and 18 pt and at
  widths of 700, 1100 and 1600 px, in the original and dark themes. No widget
  outside the bar, none overlapping, no text cut.
- Run the tests in tests/.

Report: the files changed, what changed as the user sees it, what you ran, and
what you could not test (operating systems, native theme).
```

### What to check yourself

- Open the `.ui` in Qt Designer or Qt Creator. It must load without warnings and still be
  easy to edit by hand.
- Read the diff of the `.ui`. Reject changes you did not ask for.
- Run QualCoder on your own system. An assistant usually works on Linux
  without a screen, so Windows, macOS and the native theme are yours to try.
- Ask for screenshots of before and after when the change is visual.

## 10. First time with Qt Designer or Qt Creator

### Tools

- **Qt Designer** is the program that opens `.ui` files. It comes with Qt 6.
  One way to get it is `pip install pyside6`, then run `pyside6-designer`.
  The files it saves work with PyQt6.
- **Qt Creator** is the full development environment of Qt. Opening a `.ui`
  in it shows the same editor in its Design mode, with the same panels. Use
  whichever you prefer, the files are the same. Only open and save the `.ui`,
  QualCoder does not use Qt Creator project files.
- **pyuic6** turns a `.ui` into Python. It is installed with PyQt6, which
  QualCoder already needs.

### Words used in this guide

| Word | Meaning |
| --- | --- |
| Widget | Any element of the window, such as a button, a label or a field. |
| `objectName` | The name of a widget. The Python code finds the widget by this name (`self.ui.<objectName>`). |
| Geometry | Position and size of a widget in pixels (X, Y, Width, Height). X and Y are counted from the top left corner of its container. |
| Layout | A container setting that places widgets automatically. The ribbon bars do not use one, their widgets have a fixed geometry. |
| Dynamic property | An extra property added by hand to a widget, here `role` and `card`. |
| Buddy | The field a label belongs to. |
| Tab order | The order in which the Tab key moves through the widgets. |
| Compile | Run pyuic6 to produce the `ui_<name>.py` file that QualCoder loads. |

### Where things are in Designer

- **Widget Box** (left). The widgets that can be dragged into the window.
  Tool Button is under Buttons, Label and Vertical Line under Display Widgets.
- **Object Inspector** (right, top). The tree of widgets. A widget of the bar
  must appear directly under the group box of the bar.
- **Property Editor** (right, below). The properties of the selected widget.
  The ones used here are `objectName`, `geometry`, `text`, `toolTip`,
  `accessibleName`, `iconSize`, `toolButtonStyle` and `autoRaise`. The green
  "+" adds a dynamic property.
- **Edit menu.** "Edit Tab Order" and "Edit Buddies" switch to those modes,
  "Edit Widgets" goes back to normal editing. In Qt Creator these commands are
  under Tools, Form Editor, and as buttons above the form.

Do not apply a layout to the group box of a bar (the "Lay Out" buttons of the
toolbar). If it happens by mistake, undo it or use "Break Layout".

The preview of Designer and the drawing itself show the bar as drawn for
12 pt, sometimes with texts that look cut. That is expected. The final
arrangement is only seen when QualCoder runs.

### Example: add a small button to a group

1. Make a copy of the `.ui` and of its compiled file, in case you want to go back.
2. Open `src/GUI_UIs/ui_<name>.ui` in Qt Designer or Qt Creator.
3. Select a small button of the group you want to extend, copy it and paste it.
   In the Object Inspector, check that the copy is directly under the group
   box of the bar.
4. With the copy selected, set in the Property Editor
   - `objectName`, for example `pushButton_export_notes`,
   - `text` and `toolTip`, in English,
   - `geometry`, with the same X as the other buttons of its column, Y on a
     free row (4, 30 or 56) and Height 24.
5. If the group has no free row, start a new column 2 to 4 px to the right of
   the last one. Then move the separator and everything after it to the right
   by the same amount, and widen the caption (`label_group_...`) so it covers
   the whole group.
6. Choose Edit, Edit Tab Order (in Qt Creator, Tools, Form Editor), and click
   the numbers in the order the widgets are seen. Go back with Edit Widgets.
7. Save. Compile as in section 2.
8. In the module (`src/qualcoder/<module>.py`), next to the other buttons, set
   the icon and connect the action.
   ```python
   self.ui.pushButton_export_notes.setIcon(qta.icon('mdi6.export', options=[{'scale_factor': 1.4}]))
   self.ui.pushButton_export_notes.clicked.connect(self.export_notes)
   ```
9. Run QualCoder, open the module and go through step 5 of section 2.
