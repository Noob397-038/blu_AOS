"""The Blu AOS installer, on the installer pendrive's own screen (python3 -m bluaos.installer).

  machine.py   what the computer is: how it starts, disks, memory, Wi-Fi, graphics; what stops an install
  layout.py    how a disk is divided (the design doc's fixed 64 GiB head and flexible pool)
  engine.py    the installation itself, with Linux's own tools, every command written to the log
  bootcfg.py   what the boot loader reads on the installed disk
  logs.py      logs onto the pendrive: an install's, and an installed machine's ("Collect logs")
  ui.py        the screens
"""
