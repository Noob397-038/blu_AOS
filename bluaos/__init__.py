"""Blu AOS, the Agentic Operating System: the shell that sits on top of Ubuntu Server. Blu is the agent in it."""

from bluaos import version as _version

__version__ = _version.current().number or "development"       # A.B.C.D, as image/build.sh wrote it (docs/VERSIONING.md)
