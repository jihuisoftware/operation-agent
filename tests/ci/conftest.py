"""Expose the loopback release transport to workflow tests that request it."""

from tests.scripts.test_release_r2 import r2_server

__all__ = ["r2_server"]
