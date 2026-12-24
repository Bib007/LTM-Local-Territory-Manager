"""Read-only assets from source checkout or a bundled desktop executable."""
import sys
import hashlib
from pathlib import Path


def app_dir():
    if getattr(sys, 'frozen', False):
        return Path(sys._MEIPASS) / 'app'
    return Path(__file__).resolve().parent


def templates_dir():
    if getattr(sys, 'frozen', False):
        return Path(sys._MEIPASS) / 'templates'
    return Path(__file__).resolve().parents[1] / 'templates'


def vendor_dir():
    return app_dir() / 'vendor_py'


def desktop_build_id(root=None):
    """Fingerprint shipped application code/assets, never user data.

    Preview installers may use the same version. Include every top-level code
    or UI file and the bundled date glyphs so the old server cannot be reused
    after a fix outside the import module. File paths and hashes are framed to
    avoid ambiguity; exclude caches, databases, user settings and vendor trees.
    """
    root=Path(root) if root is not None else app_dir()
    files=[path for path in root.iterdir()
           if path.is_file() and path.suffix in ('.py','.js','.css','.html')]
    glyphs=root/'vendor_fonts'/'date-glyphs.json'
    if glyphs.is_file():files.append(glyphs)
    digest=hashlib.sha256()
    for path in sorted(files,key=lambda p:p.relative_to(root).as_posix()):
        digest.update(path.relative_to(root).as_posix().encode('utf-8')+b'\0')
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:16]
