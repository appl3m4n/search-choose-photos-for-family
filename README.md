# search-choose-photos-for-family

A planned Python desktop app that helps you pick the best photos to share with your mom and family. Choose a folder, let the app suggest a shortlist, and review every choice before copying your final selection to a new folder.

## How it works

1. **Choose a folder.** Select the folder that contains your photos. Turn on **Include subfolders** if your photos are organized into albums.
2. **Scan photos.** The app looks for clear, well-exposed photos and groups duplicates or near-duplicates. It suggests the strongest photo from each group and leaves likely screenshots and potentially inappropriate images out of the shortlist by default.
3. **Review the results.** Browse **All Photos**, **Suggested**, **Excluded**, and **Selected**. Open any thumbnail for a larger preview and see why the app suggested or excluded it. Use **Add to Selection** or **Remove from Selection** to make your own choices, including restoring a photo the app excluded.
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
| **Add to Selection / Remove from Selection** | Change which photos will be exported. |
| **Undo** | Reverse the last selection change. |
| **Copy Selected Photos** | Confirm the count and copy the selected originals into a new folder. |
| **Open Output Folder** | Open the exported collection in your file manager. |

## Privacy and file handling

- Scanning and content checks run locally on your computer.
- Export copies the full-resolution photos after you confirm. The source folder and original files stay untouched.
- If two photos have the same filename, the app gives the copies unique names.
- After export, the app shows how many photos were copied and identifies any files it couldn’t copy.

## Project status

This README describes the planned first release. The app is still to be built.