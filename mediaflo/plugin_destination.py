"""Load a trusted plugin's optional output-destination adapter."""

import importlib.util
import re
import sys


def load_destination(plugin):
    if plugin.destination is None:
        return None
    name = f"mediaflo_destination_{re.sub(r'[^a-zA-Z0-9_]', '_', plugin.identifier)}"
    spec = importlib.util.spec_from_file_location(name, plugin.destination)
    if spec is None or spec.loader is None:
        raise ValueError(f"Could not load the destination adapter for {plugin.name}.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as error:
        sys.modules.pop(name, None)
        raise ValueError(f"Could not initialize the destination adapter for {plugin.name}: {error}") from error
    transfer = getattr(module, "transfer", None)
    if not callable(transfer):
        raise ValueError(f"The destination adapter for {plugin.name} must define transfer().")
    return transfer
