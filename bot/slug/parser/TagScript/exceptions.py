# Copied from slug (https://github.com/slug-discord/slug), MIT License, Copyright (c) 2026 slug.


class TagScriptError(Exception):
    pass


class WorkloadExceededError(TagScriptError):
    pass


class ProcessError(TagScriptError):
    def __init__(self, error, response=None, interpreter=None):
        self.original = error
        self.response = response
        self.interpreter = interpreter
        super().__init__(str(error))


class StopError(TagScriptError):
    def __init__(self, message=""):
        self.message = message
        super().__init__(message)


__all__ = [
    "TagScriptError",
    "WorkloadExceededError",
    "ProcessError",
    "StopError",
]
