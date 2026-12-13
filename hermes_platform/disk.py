"""Capacity of the volume serving the specified profile, never a launch-time constant."""

import shutil


def available(path):
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return None
