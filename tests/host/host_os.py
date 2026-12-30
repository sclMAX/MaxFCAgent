# SPDX-License-Identifier: LGPL-3.0-only
"""What the host tests need to check the same rule on Linux, macOS and Windows. Test modules import this next to them,
however the suite is invoked."""

import contextlib
import os
from unittest import mock

WINDOWS = os.name == "nt"  # read once: some tests patch os.name


def native(path):
    """The invented absolute ``path`` ("/usr/bin/npx") as this system writes it: on Windows with its drive and
    backslashes, elsewhere as it is."""
    return os.path.abspath(path)


def home_environ(folder):
    """The variable that makes ``folder`` the user's home folder, with the name it has on each system."""
    return {"HOME": folder, "USERPROFILE": folder}


@contextlib.contextmanager
def without_getuid():
    """``os`` without ``getuid``, as on Windows."""
    if WINDOWS:
        yield
        return
    with mock.patch.object(os, "getuid"):
        del os.getuid
        yield
