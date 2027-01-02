# Family Photo Picker

Family Photo Picker is a Python desktop app for choosing photos to share with your family. It scans a local folder, suggests a shortlist and lets you review every choice before copying your selection.

Run `python app.py` in your project environment. On Windows with the existing virtual environment, run `.\.venv\Scripts\python.exe app.py`. The interface uses Tkinter and Pillow. Choose **Try sample gallery** to practice with nine bundled photos and example picks. **Exit sample** returns to the welcome screen.

## How it works

1. **Choose a folder.** In the folder browser, click a folder to select it or double-click to open it. You can also paste a path with Ctrl+L and confirm with Ctrl+Enter. Turn on **Include subfolders** for nested albums. Set **Max suggestions** to limit the initial shortlist.
2. **Start scan.** The app looks for clear, well-exposed photos and groups near-duplicates. It suggests the strongest photo from each group and leaves likely screenshots and potentially inappropriate images out of the shortlist. Cancelling leaves the last completed selection in place.
3. **Review the results.** Scans open in **All photos**. Green checkmarks mark automatic picks and photos you add. Amber **Needs review** labels mark photos that need a decision. Red **Excluded** labels mark photos that stay out of the export. Click a thumbnail to see the entire photo and its original scan result.
4. **Copy your selection.** Check the **Selected** tab, click **Copy selected**, choose a destination and confirm the count. The export includes all selected photos, even those hidden by search or a filter. Click **Open folder** to see your copies.

## What makes a good suggestion

The app favors sharp, well-lit photos and tries to avoid filling the shortlist with multiple versions of the same shot. A technically imperfect photo can still be the one you want to share, so you can choose a different shot from any group.

Screenshots and potentially inappropriate images get a visible exclusion reason. If the app is unsure, it flags the photo for review and leaves it out of the suggested selection. You decide what’s suitable for your family.

## Gallery controls

| Control | What it does |
| --- | --- |
| **Choose folder** or Ctrl+O | Pick a new source folder. **Rescan** lets you change settings for the current one. |
| **Folder trail** | Click either of the last two folder names to browse from that location. |
| **All categories** | Filter by People, Animals, Monuments, Scenery, Events, Screenshots or Other. **Duplicates** shows all versions together, preferred shot first in scan order. Tab counts reflect the category and search. |
| **Sort by date** | Choose **Newest first**, **Oldest first** or **Scan order**. Hover over a thumbnail in date order to see its date and time. |
| **Magnifying glass** or Ctrl+F | Expand search to filter by filename or detected subject. Press Esc or click × to clear and collapse it. |
| **Grid icon** | Switch between large and compact thumbnails. |
| **Arrow keys** | Move between photos in the focused grid or preview. |
| **Enter** or click a thumbnail | Open the preview with the current selection, category, original recommendation, scan notes and file details. Press Space to toggle selection or Esc to return to the grid. |
| **Compare shots** | View the preferred photo alongside an alternative. Click either photo to inspect it or change its selection. The arrows cycle through alternatives. Each photo keeps its own selection. |
| **+** or green checkmark | Select or remove a photo. Space toggles the focused photo. |
| **×** or X in the grid | Exclude a photo that needs review. |
| **Exclude people** | Pick faces in the current selection and review matches before removing photos. |
| **Undo** or Ctrl+Z | Reverse the last selection change in the gallery. |
| **How it works** or F1 | Read the selection criteria and review tips. |

Date sorting uses the camera’s original capture time, then the digitized time, then the file’s last modification time. Files with no usable date appear last. Sorting changes the gallery and preview order only. It preserves your selections, the original ranking and the order used when copying.

## Privacy and file handling

- Scanning and content checks run locally on your computer.
- Export copies the full-resolution photos after you confirm. The source folder and original files stay untouched.
- If two photos have the same filename, the app gives the copies unique names.
- After export, the app shows how many photos were copied and identifies any files it couldn’t copy.

## Excluding people

After scanning, click **Exclude People**. Select one or more faces, then click **Review matches**. Uncheck photos you want to keep before confirming removal. A group shot counts once even if several chosen people appear. **Undo** restores the whole batch.

Check **Selected** before copying. The app can miss faces, split one person into several groups or group different people together. It looks at who appears in the pictures and cannot identify who sent them. This is a one-time change to the current selection. You can manually add photos back. A rescan starts fresh.

Face matching runs locally. The app keeps face comparisons in memory and does not save a face database. On a fresh checkout, install OpenCV with NumPy and run `python setup_faces.py` once to download the YuNet and SFace models from OpenCV Zoo. No photos are sent during setup.

## Interface tests

Run `python -m unittest -v test_gallery test_photo_dates` in a desktop session with Tk available. These tests use sample images and temporary directories. They exercise date handling, folder navigation, search, scan settings, scrolling, filters, preview, face review, undo, cancellation and copying without opening a personal photo library.
