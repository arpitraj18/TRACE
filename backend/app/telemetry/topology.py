"""The simulated application: six services and who calls whom.

Dependency direction: `order-service` *calls* `payment-service`, so
`order-service` depends on `payment-service`. When payment-service fails, the
failure propagates *against* the call direction, to its callers (order-service).

    order-service ──> auth-service
          │  ├──────> catalog-service ──> inventory-service
          │  ├──────> inventory-service
          │  ├──────> payment-service ──> auth-service
          │  └──────> notification-service
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ServiceProfile:
    name: str
    display_name: str
    description: str
    tier: str
    dependencies: tuple[str, ...]
    # Normal operating baselines (per 30-second sample).
    cpu: float
    memory: float
    latency_ms: float
    error_rate: float  # percent of requests
    requests: float  # requests per sample
    db_connections: float
    db_pool_max: float
    endpoints: tuple[str, ...] = field(default_factory=tuple)


SERVICES: dict[str, ServiceProfile] = {
    p.name: p
    for p in [
        ServiceProfile(
            "auth-service", "Authentication Service",
            "Issues and validates session tokens for every customer-facing request.",
            "core", (), cpu=28, memory=42, latency_ms=35, error_rate=0.25, requests=900,
            db_connections=12, db_pool_max=40, endpoints=("POST /v1/token", "GET /v1/validate"),
        ),
        ServiceProfile(
            "catalog-service", "Product Catalogue Service",
            "Serves product listings, search results and product detail pages.",
            "edge", ("inventory-service",), cpu=35, memory=55, latency_ms=60, error_rate=0.3,
            requests=650, db_connections=15, db_pool_max=40,
            endpoints=("GET /v1/products", "GET /v1/products/{id}"),
        ),
        ServiceProfile(
            "inventory-service", "Inventory Service",
            "Tracks stock levels and reserves items for pending orders.",
            "core", (), cpu=30, memory=48, latency_ms=45, error_rate=0.2, requests=520,
            db_connections=18, db_pool_max=50, endpoints=("GET /v1/stock/{sku}", "POST /v1/reservations"),
        ),
        ServiceProfile(
            "payment-service", "Payment Service",
            "Authorises and captures card payments through an external payment gateway.",
            "core", ("auth-service",), cpu=32, memory=50, latency_ms=120, error_rate=0.4,
            requests=180, db_connections=20, db_pool_max=50,
            endpoints=("POST /v1/payments/authorize", "POST /v1/payments/capture"),
        ),
        ServiceProfile(
            "order-service", "Order Service",
            "Orchestrates checkout: validates the session, reserves stock, takes payment, notifies.",
            "edge",
            ("auth-service", "catalog-service", "inventory-service", "payment-service", "notification-service"),
            cpu=38, memory=58, latency_ms=210, error_rate=0.35, requests=200, db_connections=22,
            db_pool_max=60, endpoints=("POST /v1/orders", "GET /v1/orders/{id}"),
        ),
        ServiceProfile(
            "notification-service", "Notification Service",
            "Sends order confirmation e-mails and push notifications asynchronously.",
            "support", (), cpu=18, memory=36, latency_ms=80, error_rate=0.2, requests=210,
            db_connections=6, db_pool_max=20, endpoints=("POST /v1/notify",),
        ),
    ]
}

SERVICE_NAMES: list[str] = list(SERVICES)


def callers_of(service: str) -> list[str]:
    """Services that call `service` directly (they are hurt when `service` fails)."""
    return [s for s, p in SERVICES.items() if service in p.dependencies]


def callees_of(service: str) -> list[str]:
    return list(SERVICES[service].dependencies)


def propagation_hops(root: str) -> dict[str, int]:
    """Breadth-first search over callers: {service: hops away from root}, excluding root."""
    hops: dict[str, int] = {}
    queue: deque[tuple[str, int]] = deque([(root, 0)])
    seen = {root}
    while queue:
        current, depth = queue.popleft()
        for caller in callers_of(current):
            if caller not in seen:
                seen.add(caller)
                hops[caller] = depth + 1
                queue.append((caller, depth + 1))
    return hops


def transitive_dependents(service: str) -> set[str]:
    """All services that directly or indirectly call `service`."""
    return set(propagation_hops(service))


def directly_connected(a: str, b: str) -> bool:
    return b in SERVICES[a].dependencies or a in SERVICES[b].dependencies


def dependency_edges(services: list[str] | None = None) -> list[tuple[str, str]]:
    """(caller, callee) edges, optionally restricted to a subset of services."""
    names = set(services) if services else set(SERVICES)
    return [(s, d) for s, p in SERVICES.items() for d in p.dependencies if s in names and d in names]
