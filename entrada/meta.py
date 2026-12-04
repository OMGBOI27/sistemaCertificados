"""Identifica a instância EC2 (id e zona) pelo serviço de metadados (IMDSv2)."""
import os
import urllib.request

_BASE = "http://169.254.169.254/latest"


def _identificar():
    try:
        req = urllib.request.Request(
            _BASE + "/api/token", method="PUT",
            headers={"X-aws-ec2-metadata-token-ttl-seconds": "300"})
        token = urllib.request.urlopen(req, timeout=1).read().decode()

        def get(caminho):
            r = urllib.request.Request(
                _BASE + "/meta-data/" + caminho,
                headers={"X-aws-ec2-metadata-token": token})
            return urllib.request.urlopen(r, timeout=1).read().decode()

        return get("instance-id"), get("placement/availability-zone")
    except Exception:
        return os.environ.get("INSTANCIA", "local"), os.environ.get("ZONA", "local")


INSTANCIA, ZONA = _identificar()
