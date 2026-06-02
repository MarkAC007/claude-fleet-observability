"""Panel modules for the M3 multi-user dashboard.

Each module exposes a single function with the signature:

  panel_fn(ctx, params, *, ch, prom, store) -> dict

`ctx` is an `AuthCtx`; `params` is the request query dict; `ch`/`prom` are
ChClient/PromClient instances; `store` is the UserStore. Tests inject
`InMemoryChClient` + `InMemoryPromClient` + `InMemoryUserStore` to run
in-process.

`cfo_web.app` wires the production singletons via FastAPI dependencies.
"""
