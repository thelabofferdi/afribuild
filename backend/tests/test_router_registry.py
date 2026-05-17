from __future__ import annotations

import importlib
import pkgutil

from app.api.v1 import router_registry
import app.api.v1.routes as routes_pkg


def test_router_registry_includes_every_route_module_router() -> None:
    route_routers: list[object] = []

    for module_info in pkgutil.iter_modules(routes_pkg.__path__):
        if module_info.name == "__init__":
            continue

        module = importlib.import_module(f"{routes_pkg.__name__}.{module_info.name}")
        router = getattr(module, "router", None)
        if router is not None:
            route_routers.append(router)

    registry_router_ids = [id(router) for router in router_registry.V1_ROUTERS]

    assert len(registry_router_ids) == len(set(registry_router_ids)), "V1_ROUTERS contains duplicate router objects"
    assert len(route_routers) == len(router_registry.V1_ROUTERS)

    missing_router_ids = {id(router) for router in route_routers} - set(registry_router_ids)
    assert not missing_router_ids, "Some route modules expose a router but are not registered"
