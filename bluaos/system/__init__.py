"""The real machine: everything here asks the system it runs on, and nothing here is invented.

Each module is one kind of thing the shell needs from the machine (the radios and the mixer, the
battery, what is running, what is stored). Every one of them answers "not there" when the hardware or
the service behind it is missing: a missing Bluetooth adapter is a control that is not shown, never
an exception and never an empty panel.
"""
