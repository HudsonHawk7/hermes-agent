"""Named failures for the scene-builder store, quote, and send. Status is an HTTP code for the router."""

_SECRET_KEYS = frozenset({"token", "password", "pat", "secret", "bearer", "apikey", "api_key"})


class SceneBuilderError(Exception):
    def __init__(self, status, message, field=None):
        super().__init__(message)
        self.status = status
        self.field = field


def refuse_secrets(obj, path=""):
    if isinstance(obj, dict):
        for key, value in obj.items():
            here = f"{path}.{key}" if path else key
            normalized = str(key).lower().replace("-", "").replace("_", "")
            if normalized in {item.replace("_", "") for item in _SECRET_KEYS}:
                raise SceneBuilderError(400, f"refusing secret field {here}", field=here)
            refuse_secrets(value, here)
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            refuse_secrets(value, f"{path}[{index}]")
