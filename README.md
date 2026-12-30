# search-choose-photos-for-family

A planned Python desktop app that helps you pick the best photos to share with your mom and family. Choose a folder, let the app suggest a shortlist, and review every choice before copying your final selection to a new folder.

## How it works

1. **Choose a folder.** Select the folder that contains your photos. Turn on **Include subfolders** if your photos are organized into albums.
2. **Scan photos.** The app looks for clear, well-exposed photos and groups duplicates or near-duplicates. It suggests the strongest photo from each group and leaves likely screenshots and potentially inappropriate images out of the shortlist by default.
3. **Review the results.** Scans open in **All Photos**. Scroll with the mouse wheel, trackpad, or scrollbar. Green **Selected** cards include automatic picks and photos you add. Amber **Needs Review** cards need a decision. Red **Excluded** cards stay out of the export. Click a filter to see only those photos or a thumbnail to see a larger preview and the original scan result.
4. **Export your selection.** Check the **Selected** tab, choose where to save the new folder, and click **Copy Selected Photos**. When the copy finishes, click **Open Output Folder** to see the exported photos.

## What makes a good suggestion

The app favors sharp, well-lit photos and tries to avoid filling the shortlist with multiple versions of the same shot. A technically imperfect photo can still be the one you want to share, so you can choose a different shot from any group.

Screenshots and potentially inappropriate images get a visible exclusion reason. If the app is unsure, it flags the photo for review and leaves it out of the suggested selection. You decide what’s suitable for your family.

## Gallery controls

| Control | What it does |
| --- | --- |
| **Choose Folder** | Pick the source folder. |
| **Scan Photos / Cancel Scan** | Start or stop scanning and see progress. |
| **Preview** | Open a larger image and see its filename and selection reason. |
| **Select / Remove** | Add a photo to Selected or move it to Excluded. |
| **Exclude** | Finish reviewing a photo without adding it to Selected. |
| **Exclude People** | Pick faces in the current selection and review matches before removing photos. |
| **Undo** | Reverse the last selection change. |
| **Copy Selected Photos** | Confirm the count and copy the selected originals into a new folder. |
| **Open Output Folder** | Open the exported collection in your file manager. |

## Privacy and file handling

- Scanning and content checks run locally on your computer.
- Export copies the full-resolution photos after you confirm. The source folder and original files stay untouched.
- If two photos have the same filename, the app gives the copies unique names.
- After export, the app shows how many photos were copied and identifies any files it couldn’t copy.

## Excluding people

After scanning, click **Exclude People**. Select one or more faces, then click **Review matches**. Uncheck photos you want to keep before confirming removal. A group shot counts once even if several chosen people appear. **Undo** restores the whole batch.

Check **Selected** before copying. The app can miss faces, split one person into several groups or group different people together. It looks at who appears in the pictures and cannot identify who sent them. This is a one-time change to the current selection. You can manually add photos back. A rescan starts fresh.

Face matching runs locally. The app keeps face comparisons in memory and does not save a face database. On a fresh checkout, install OpenCV with NumPy and run `python setup_faces.py` once to download the YuNet and SFace models from OpenCV Zoo. No photos are sent during setup.
