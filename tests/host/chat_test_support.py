"""Shared chat test helpers. Test modules import this next to them, however the suite is invoked."""


class FakeProviders:
    """Stands in for freecad.maxfcagent.chat.providers: ``offered`` is what ``available()`` returns (or an
    exception it raises), ``saved_id`` the stored choice; ``save`` calls are recorded in ``saves``."""

    def __init__(self, offered, saved_id=""):
        self.offered = offered
        self.saved_id = saved_id
        self.saves = []
        self.picks = {}

    def available(self):
        if isinstance(self.offered, Exception):
            raise self.offered
        return [dict(p) for p in self.offered]

    def saved(self):
        return self.saved_id

    def save(self, provider_id):
        self.saves.append(provider_id)

    def saved_picks(self, provider_id):
        return dict(self.picks.get(provider_id, {}))

    def save_pick(self, provider_id, config_id, value):
        self.picks.setdefault(provider_id, {})[config_id] = value
        self.saved_id = provider_id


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
