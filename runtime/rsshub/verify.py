"""Check Docker Compose's resolved model without starting either service."""
import json
import sys

model = json.load(sys.stdin)
services = model["services"]
assert set(services) == {"offline", "admitted"}
for name, service in services.items():
    assert service["image"] == "ghcr.io/diygod/rsshub@sha256:f22e220382555e9963dea224b7e70c80e0ca73dce26dc5c6ea1705a976113efa"
    assert service["platform"] == "linux/amd64"
    assert service["restart"] == "no"
    assert service["cap_drop"] == ["NET_RAW"]
    assert service["security_opt"] == ["no-new-privileges:true"]
    assert not any(service.get(key) for key in (
        "volumes", "configs", "secrets", "build", "privileged", "cap_add", "devices",
        "command", "entrypoint", "env_file", "volumes_from",
    ))
    host = "127.0.0.1" if name == "offline" else "0.0.0.0"
    assert service["environment"] == {"CACHE_TYPE": "memory", "PORT": "1200", "HOST": host}
    assert service["healthcheck"]["test"][-1] == "http://127.0.0.1:1200/healthz"

offline = services["offline"]
assert offline["network_mode"] == "none"
assert not offline.get("networks") and not offline.get("ports")
admitted = services["admitted"]
assert admitted["profiles"] == ["reviewed"]
assert not admitted.get("network_mode") and set(admitted["networks"]) == {"feeds"}
assert not model["networks"]["feeds"].get("external")
port, = admitted["ports"]
assert (port["host_ip"], str(port["published"]), port["target"], port["protocol"]) == (
    "127.0.0.1", "18081", 1200, "tcp",
)
print("RSSHub Compose configuration verified")
