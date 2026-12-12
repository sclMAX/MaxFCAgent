# SPDX-License-Identifier: LGPL-3.0-only
"""Structured tool errors; codes match the bridge protocol (S8)."""

import difflib

UNKNOWN_TOOL = "unknown_tool"
INVALID_PARAMS = "invalid_params"
BAD_REFERENCE = "bad_reference"
GUI_REQUIRED = "gui_required"
EXECUTION_ERROR = "execution_error"


class ToolError(Exception):
    """An error a tool call reports to the agent: ``{code, message, details?}``."""

    def __init__(self, code, message, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def to_dict(self):
        error = {"code": self.code, "message": self.message}
        if self.details is not None:
            error["details"] = self.details
        return error


def closest(word, options, n=5):
    """The options most similar to ``word`` (case-insensitive), best first."""
    lowered = {}
    for option in options:
        lowered.setdefault(option.lower(), option)
    matches = difflib.get_close_matches(word.lower(), list(lowered), n=n, cutoff=0.5)
    return [lowered[m] for m in matches]
