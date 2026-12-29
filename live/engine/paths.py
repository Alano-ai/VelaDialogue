"""Keep legacy native file readers away from non-ASCII directory names."""
from contextlib import chdir, contextmanager
from pathlib import Path
from threading import RLock
import os

_initializing = RLock()


@contextmanager
def model_folder(folder):
    """Use Unicode SetCurrentDirectory and pass relative names to Kaldi FST.

    Only model initialization uses this scope. Native inference loads the
    resources eagerly. The rest of the application uses absolute paths and
    explicit child working directories.
    """
    with _initializing:
        directory = Path(folder).resolve()
        if (os.name == "nt" and directory.is_dir()
                and (not str(directory).isascii() or "," in str(directory))):
            with chdir(directory):
                yield Path(".")
        else:
            yield directory
