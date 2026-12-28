"""The plugin's Python adapter (optional). MediaFlo runs action() on a worker thread; `host` has report(), tr(), a data
folder, and more: see "Worker adapters" in docs/plugins.md."""


def action(name, options, host):
    if name == "hello":
        host.report(host.tr("Saying hello…"), 0.5)
        return host.tr("Hello, {name}!").format(name=options.get("name", ""))
    return ""
