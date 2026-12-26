"""open-prep: everything an open needs from Python in one process (Python start-up is 1.5 s or more on the Kindle).
The KOSync fetch starts first and runs while the conversion does; the position is mapped after the conversion."""


def open_prep(cfg, path: str, convert_fn, *, convert: bool = False, sync: bool = False, lookup: bool = False,
              manual: bool = False) -> dict:
    """{"convert": convert's answer | None, "pull": kosync-pull's answer | None, "candidates": kosync-candidates' answer |
    None, "pull_error": why the pull failed (only then)}. A conversion failure raises; the network never does.
    manual (Pull progress): the server only, no conversion and no lookup."""
    if manual:
        convert = lookup = False
    net = None
    if sync:
        from . import kosync  # lazy: a plain convert must not pay for the module
        if manual or kosync.auto_on(cfg):  # "Sync automatically" off: no pull, no request
            net = kosync.OpenPull(cfg, path, lookup)
    out = {"convert": convert_fn() if convert else None, "pull": None, "candidates": None}
    if net is not None:
        out.update(net.finish())
    return out
