"""Claude /v1/messages with three loopback upstreams and the installed shim."""
import json

import pytest
from test_model_routes import failover_proxy, routes  # noqa: F401


@pytest.mark.parametrize("mode", ["routing", "aggregate"])
@pytest.mark.parametrize("failover_proxy", ["claude"], indirect=True, ids=["claude"])
def test_dispatch(failover_proxy, mode):
    proxy = failover_proxy
    routes.control("claude", {"action": "mode", "mode": mode})
    observed = []

    def request(expected, status=200):
        proxy.seen.clear()
        code, body = proxy.send()
        observed.append({"http": code, "received": list(proxy.seen)})
        assert code == status
        assert proxy.seen == [(pid, "m") for pid in expected]
        if status == 200:
            assert body == expected[-1].encode()

    for chain in ("A", "AB", "ABC"):
        request(chain)
        proxy.replies[chain[-1]] = 503
    request("ABC", 400)
    proxy.replies.clear()
    request("A")
    routes.control("claude", {"action": "reorder", "order": ["B", "A", "C"]})
    request("B")
    for policy, expected in (("disabled", "A"), ("enabled", "B")):
        routes.control("claude", {"action": "eligibility", "provider": "B", "mode": mode,
                                  "policy": policy})
        request(expected)
    print("EVIDENCE=" + json.dumps(observed))
