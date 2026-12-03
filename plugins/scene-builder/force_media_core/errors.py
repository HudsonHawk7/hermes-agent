from .credentials import CredentialError
from .credentials import ForceAuthError
from .credentials import NotGranted
from .local_pictures import PictureRefused
from .settings import SettingsError


class CreditError(RuntimeError):
    pass


class StillRunning(RuntimeError):
    """Sogni outran the wait budget. ``project`` and ``dest`` let a late fetch finish the picture."""

    def __init__(self, message, *, project=None, dest=None, late_fetch=None):
        super().__init__(message)
        self.project = project
        self.dest = dest
        self.late_fetch = late_fetch


class ProviderTimeout(RuntimeError):
    pass


class LateFetchError(RuntimeError):
    """The background --result follow-up failed or could not be started."""


class LikenessRequired(RuntimeError):
    """Sogni error 4103: the one-time likeness and consent agreement is not accepted. Never retried."""


class LiveGateClosed(RuntimeError):
    """A paid Seedream / Wan call was refused because this profile is not allowed to make one."""


def error_type(exc):
    if isinstance(exc, PictureRefused):
        return "invalid_argument"
    if isinstance(exc, SettingsError):
        return "setting_missing"
    if isinstance(exc, LikenessRequired):
        return "likeness"
    if isinstance(exc, LiveGateClosed):
        return "live_gate"
    if isinstance(exc, NotGranted):
        return "not_granted"
    if isinstance(exc, ForceAuthError):
        return "force_auth"
    if isinstance(exc, CredentialError):
        return "auth_required"
    if isinstance(exc, CreditError):
        return "credits"
    if isinstance(exc, StillRunning):
        return "still_running"
    if isinstance(exc, LateFetchError):
        return "late_fetch_failed"
    if isinstance(exc, ProviderTimeout):
        return "timeout"
    return "api_error"
