class SettingsError(RuntimeError):
    pass


def require(cfg, dotted_name, expected_type, rule=lambda value: True):
    value = cfg
    try:
        for part in dotted_name.split("."):
            value = value[part]
    except (KeyError, TypeError):
        raise SettingsError(f"{dotted_name} is not set in this profile's config.yaml") from None
    if isinstance(expected_type, tuple):
        valid_type = isinstance(value, expected_type) and not isinstance(value, bool)
    else:
        valid_type = type(value) is expected_type
    if not valid_type or not rule(value):
        raise SettingsError(f"{dotted_name} is invalid in this profile's config.yaml")
    return value
