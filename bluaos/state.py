"""The states Blu can be in. Anything that wants Blu to react sets one of these."""

from enum import StrEnum


class BluState(StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    WORKING = "working"
    HAND_RAISED = "hand-raised"   # in a meeting: Blu was called by name and waits for the floor
