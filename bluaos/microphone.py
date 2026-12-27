"""The microphone switch: whether anything in Blu AOS may hear the microphone at all.

It is off unless the person turns it on, and it stays as they leave it, through a restart and an update (it is one of
their settings, kept in their Home). Off means off everywhere: the machine's input is muted, so that no app hears it
(the Browser included), and the sound process never opens its microphone ear, so the nucleus hears only what the
computer plays. While it is on, the top bar's microphone button is lit and marked, so it is never on unseen.

There is one switch and everything goes through it: Settings › Sound, quick settings, the top bar's microphone button
and the keyboard's microphone key all ask bluaos.controls.ControlsService (`set_on` or `toggle` of "microphone"),
which keeps the choice here and has the machine follow it (`keep_microphone`). Blu, when it needs the voice, asks the
same way, and the person sees it:

    shell.controls.set_on("microphone", True)       # Blu wants to hear; False when it is done
    shell.controls.control("microphone").on         # whether the machine's input is on now
    bluaos.microphone.chosen()                      # whether the switch is on
"""

from bluaos import settings

SETTING = "microphone.on"


def chosen() -> bool:
    """Whether the switch is on: False until the person (or Blu, asking) turns it on."""
    return settings.get(SETTING, False) is True


def choose(on: bool) -> bool:
    """Keep the switch's new position; False if it could not be written (it still applies until the shell stops)."""
    return settings.put(SETTING, bool(on))
