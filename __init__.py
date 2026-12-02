"""Register Notte as a Hermes cloud browser provider."""

def register(ctx) -> None:
    from .provider import NotteBrowserProvider

    ctx.register_browser_provider(NotteBrowserProvider())
