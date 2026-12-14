"""Shared chat test helpers. Test modules import this next to them, however the suite is invoked."""


class FakeTurns:
    """Stands in for freecad.maxfcagent.turns, with its begin/end pairing rule."""

    class TurnError(Exception):
        pass

    def __init__(self):
        self.calls = []
        self.running = False
        self.undo_result = {"Unnamed": 3}
        self.undo_error = None

    def begin(self):
        if self.running:
            raise self.TurnError("a turn is already running; end it first")
        self.running = True
        self.calls.append("begin")

    def end(self):
        if not self.running:
            raise self.TurnError("no turn is running")
        self.running = False
        self.calls.append("end")
        return {}

    def undo_turn(self):
        self.calls.append("undo")
        if self.undo_error:
            raise self.TurnError(self.undo_error)
        return dict(self.undo_result)
