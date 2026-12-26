"""The sheets a KiCad root schematic reaches, through each sheet symbol's `Sheetfile`. Python 3.9 (KiCad's),
standard library only.

KiCad resolves a Sheetfile against the folder of the sheet that holds it: a block's sheet in a folder of its own
names its sub-sheets as siblings. files() follows that rule from the root, reads each sheet once, skips a missing
one, and stays inside the root's folder (a sheet named outside it is not a part of the project's tree). A sheet
reached through a link (the file or a folder on its way) is refused with ValueError: the tree is read only from
the project's own files."""
import os
import re
import stat

SHEETFILE = re.compile(r'\(property "Sheetfile" "([^"]+)"')


def files(root):
    """The root sheet and every sheet it reaches, relative to the root's folder (with / between folders), sorted."""
    folder, todo, seen = os.path.dirname(os.path.abspath(root)), [os.path.basename(root)], []
    while todo:
        rel = todo.pop()
        path = os.path.join(folder, rel)
        if rel in seen or rel.startswith("..") or os.path.isabs(rel):
            continue
        _no_link(folder, rel)
        if not os.path.isfile(path):
            continue
        seen.append(rel)
        with open(path, encoding="utf-8") as fh:
            names = SHEETFILE.findall(fh.read())
        todo += [os.path.normpath(os.path.join(os.path.dirname(rel), n)).replace(os.sep, "/") for n in names]
    return sorted(seen)


def _no_link(folder, rel):
    """ValueError when REL, or a folder on its way from FOLDER, is a link."""
    parts = rel.split("/")
    for i in range(1, len(parts) + 1):
        try:
            mode = os.lstat(os.path.join(folder, *parts[:i])).st_mode
        except FileNotFoundError:          # a missing sheet is skipped
            return
        if stat.S_ISLNK(mode):
            raise ValueError(f"{rel}: {'/'.join(parts[:i])} is a link; a project's sheets are its own files")
