"""Offline TLS smoke test of locally built images. Only creates a disposable Compose project."""

import json
import os
import secrets
import socket
import ssl
import subprocess
import tempfile
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from pathlib import Path
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.config import ROOT

API = "skillpath-m6-check-api:local"
GATEWAY = "skillpath-m6-check-gateway:local"
SITE = "learn.example.org"
# All private data goes through stdin. No bind mount, env variable, CLI argument or log contains it.
PREPARE = """
import json,sys,os,pathlib
values=json.load(sys.stdin)
for service, names in {"initdb":["pg_admin"],"setup":["pg_admin","db_password"],
        "web":["db_password"],"nginx":["tls_cert","tls_key","tls_ca"]}.items():
    directory=pathlib.Path('/isolated')/service
    directory.mkdir()
    for name in names:
        path=directory/name
        path.write_text(values[name])
        os.chown(path,0,10001)
        path.chmod(0o440)
privacy=pathlib.Path("/isolated/privacy")
privacy.mkdir(mode=0o700)
os.chown(privacy,10001,10001)
"""
FIRST_ADMIN = """
import sys
from app.auth import hasher
from app.config import Settings
from app.create_admin import insert_first_admin
with Settings.load().engine(admin=True).begin() as db:
    insert_first_admin(db,'test_admin',hasher.hash(sys.stdin.read()))
"""


def certificates() -> dict[str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, SITE)])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(SITE)]), False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
        .sign(key, hashes.SHA256())
        .public_bytes(serialization.Encoding.PEM)
        .decode()
    )
    return {
        "tls_cert": cert,
        "tls_ca": cert,
        "tls_key": key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode(),
        "pg_admin": secrets.token_urlsafe(32),
        "db_password": secrets.token_urlsafe(32),
    }


def overrides(volume: str, commands: dict[str, list[str]] | None = None) -> str:
    # Windows bind mounts cannot enforce Linux owner/group modes. The test uses private subdirectories
    # with exactly the same file names, effective mode and per-service visibility as the Linux host.
    content = "services:\n"
    for service in ("initdb", "setup", "web", "worker", "nginx"):
        section = "web" if service == "worker" else service
        content += f"""  {service}:
    secrets: !reset []
    restart: "no"
    volumes:{" !override" if service == "setup" else ""}
      - type: volume
        source: fixture
        target: /run/secrets
        read_only: true
        volume:
          subpath: {section}
"""
        if service == "setup":
            content += """      - type: volume
        source: fixture
        target: /var/lib/skillpath-ops/privacy
        read_only: false
        volume:
          subpath: privacy
"""
        if service != "nginx":
            content += "    environment:\n      COMPOSE_PROJECT_NAME: skillpath-prod\n"
        if service == "nginx":
            content += '    ports: !override ["127.0.0.1::8443"]\n'
        if commands and service == "setup":
            # The synthetic session list goes straight to the client over the attached pipe.
            content += "    logging: !override {driver: none}\n"
        if commands and service in ("web", "worker"):
            content += f"    command: {json.dumps(commands[service])}\n"
        # Accelerate startup only for the short smoke test. D07 measures the
        # original Compose probe schedule, including readiness queries.
        if not commands and service in ("web", "worker", "nginx"):
            content += "    healthcheck:\n      interval: 4s\n      start_period: 4s\n"
    return content + f"volumes:\n  fixture:\n    external: true\n    name: {volume}\n"


def docker(args: list[str], payload: str | None = None) -> str:
    run = subprocess.run(
        ["docker", *args],
        input=payload or "",
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        env={**os.environ, "SP_BACKEND_IMAGE": API, "SP_GATEWAY_IMAGE": GATEWAY},
        timeout=180,
    )
    if run.returncode:
        # Credentials are never printed, even if the command fails.
        raise RuntimeError(f"docker {args[0]} failed (exit {run.returncode})")
    return run.stdout.strip()


class GatewayConnection(HTTPConnection):
    """Verify the site name against this project's CA, but only dial loopback."""

    default_port = 443

    def __init__(self, port: int, context: ssl.SSLContext):
        super().__init__(SITE, 443, timeout=10)
        self.local_port = port
        self.context = context

    def connect(self):
        with socket.create_connection(("127.0.0.1", self.local_port), timeout=10) as sock:
            self.sock = self.context.wrap_socket(sock, server_hostname=SITE)


def tls_context(ca: str) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=ca)
    return context


def exercise(port: int, ca: str, password: str):
    ctx = tls_context(ca)

    def request(path, expected, method="GET", headers=None, body=None):
        with closing(GatewayConnection(port, ctx)) as connection:
            connection.request(
                method,
                path,
                json.dumps(body).encode() if body else None,
                {
                    "Host": SITE,
                    "Origin": "https://" + SITE,
                    "X-SkillPath-Client": "web",
                    "Content-Type": "application/json",
                    **(headers or {}),
                },
            )
            response = connection.getresponse()
            raw = response.read()
            if response.status != expected:
                raise RuntimeError(f"{path} returned {response.status}, expected {expected}")
            assert response.getheader("strict-transport-security") and response.getheader(
                "content-security-policy"
            )
            if path.startswith("/api"):
                assert response.getheader("cache-control") == "no-store"
            result = response.headers
        print(method, path, expected, flush=True)
        return raw, result

    assert b"SkillPath" in request("/", 200)[0]
    request("/goals", 200)
    request("/api/v1/openapi.json", 404)
    request("/api/v1/auth/session", 401)
    path = "/api/v1/auth/session"
    login = {"username": "test_admin", "password": password}
    request(path, 403, "POST", {"Origin": "https://elsewhere.example"}, login)
    raw, headers = request(path, 200, "POST", body=login)
    token = json.loads(raw)["data"]["csrf_token"]
    cookie = headers["set-cookie"]
    assert cookie.startswith("__Host-skillpath=")
    assert all(flag in cookie.lower() for flag in ("secure", "httponly", "samesite=lax", "path=/"))
    session = {"Cookie": cookie.partition(";")[0]}
    assert not json.loads(request("/api/v1/workspace", 200, headers=session)[0])["data"]["goals"]
    request("/api/v1/admin/knowledge", 200, headers=session)
    request(path, 403, "DELETE", session)
    request(path, 204, "DELETE", {**session, "X-CSRF-Token": token})
    request(path, 401, headers=session)
    return (cookie.partition(";")[0], token)


@contextmanager
def isolated_project(commands: dict[str, list[str]] | None = None):
    """Start a fresh database in a random project. No local deployment files or shared volumes."""
    if not __debug__:
        raise RuntimeError("Run without Python optimization")
    if os.environ.get("DOCKER_HOST") or os.environ.get("DOCKER_CONTEXT"):
        raise RuntimeError("Use the default local Docker engine.")
    endpoint = docker(["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
    if not endpoint.startswith(("npipe:", "unix:")):
        raise RuntimeError("Only use a local Docker socket")
    for image in (API, GATEWAY):
        docker(["image", "inspect", image, "--format", "{{.Id}}"])
    project = "spcheck" + uuid4().hex
    volume = project + "_secrets"
    material = certificates()
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "test.yaml"
        file.write_text(overrides(volume, commands), encoding="utf8")
        empty = Path(tmp) / "empty.env"
        empty.touch()
        cmd = [
            "compose",
            "--env-file",
            str(empty),
            "-p",
            project,
            "--profile",
            "ops",
            "-f",
            "compose.prod.yaml",
            "-f",
            str(file),
        ]

        def compose(*args, payload=None):
            return docker([*cmd, *args], payload)

        config = json.loads(compose("config", "--format", "json"))
        assert config["name"] == project
        assert config["volumes"]["pgdata"]["name"] == project + "_pgdata"
        assert not config["volumes"]["pgdata"].get("external")
        assert config["volumes"]["fixture"]["name"] == volume
        assert all(
            n["name"].startswith(project + "_") and not n.get("external")
            for n in config["networks"].values()
        )
        assert all(config["networks"][n]["internal"] for n in ("data", "proxy"))
        for name, service in config["services"].items():
            assert not service.get("secrets")
            assert all(v["type"] == "volume" for v in service.get("volumes", []))
            if name != "nginx":
                assert not service.get("ports")
            if name in ("web", "worker", "setup", "db"):
                assert set(service["networks"]) <= {"data", "proxy"}
        if commands:
            assert config["services"]["setup"]["logging"]["driver"] == "none"
        ports = config["services"]["nginx"]["ports"]
        assert len(ports) == 1 and ports[0]["host_ip"] == "127.0.0.1"
        if docker(["ps", "-a", "-q", "--filter", f"label=com.docker.compose.project={project}"]):
            raise RuntimeError("Project already in use")
        for resource in ("volume", "network"):
            if docker([resource, "ls", "-q", "--filter", f"name={project}"]):
                raise RuntimeError("Project resources already in use")
        print("Isolated project", project, flush=True)
        docker(["volume", "create", volume])
        stage = "prepare"
        try:
            docker(
                [
                    "run",
                    "--rm",
                    "--pull=never",
                    "-i",
                    "--network",
                    "none",
                    "--user",
                    "0:0",
                    "--mount",
                    f"type=volume,source={volume},target=/isolated",
                    API,
                    "python",
                    "-c",
                    PREPARE,
                ],
                json.dumps(material),
            )
            began = time.perf_counter()
            stage = "initdb"
            compose("run", "--rm", "-T", "--no-deps", "--pull", "never", "initdb")
            stage = "db"
            compose("up", "-d", "--wait", "--pull", "never", "--no-build", "db")
            stage = "setup"
            compose("run", "--rm", "-T", "--no-deps", "--pull", "never", "setup")
            stage = "isolated test"
            yield compose, material, began
        except Exception:
            print("Failed at", stage, flush=True)
            raise
        finally:
            # The random project and its generated volume have been verified above.
            compose("down", "--volumes", "--timeout", "8")
            docker(["volume", "rm", volume])
            print("Removed temporary project and volumes", flush=True)


def start_services(compose) -> int:
    compose(
        "up",
        "-d",
        "--no-build",
        "--pull",
        "never",
        "--wait",
        "--wait-timeout",
        "100",
        "web",
        "worker",
        "nginx",
    )
    host, port = compose("port", "nginx", "8443").rsplit(":", 1)
    assert host == "127.0.0.1"
    return int(port)


def main():
    password = secrets.token_urlsafe(26)
    with isolated_project() as (compose, material, began):
        # A fresh production install must include both catalogs without publishing them.
        catalog = compose(
            "exec",
            "-T",
            "db",
            "psql",
            "-h",
            "/tmp",
            "-U",
            "postgres",
            "-d",
            "skillpath_prod",
            "-Atc",
            """
            SELECT (SELECT count(*) FROM goal_templates),
                   EXISTS (SELECT 1 FROM goal_templates WHERE code='python-basics'),
                   (SELECT count(*) FROM resources),
                   (SELECT count(*) FROM resource_items),
                   NOT EXISTS (SELECT 1 FROM resources WHERE status <> 'preview'),
                   NOT EXISTS (SELECT 1 FROM users)
            """,
        )
        assert catalog == "8|t|9|37|t|t", "Check production catalog and account isolation"
        print("Both catalogs imported as preview, no demo users", flush=True)
        # A second ephemeral maintenance process must read the same protected decisions.
        for _ in range(2):
            compose(
                "run",
                "--rm",
                "-T",
                "--no-deps",
                "--pull",
                "never",
                "setup",
                "python",
                "-m",
                "app.privacy_maintenance",
                "snapshot",
                "--database",
                "skillpath_prod",
            )
        print("Two maintenance processes shared a private manifest", flush=True)
        compose(
            "run",
            "--rm",
            "-T",
            "--no-deps",
            "--pull",
            "never",
            "setup",
            "python",
            "-c",
            FIRST_ADMIN,
            payload=password,
        )
        port = start_services(compose)
        print("Ready (seconds)", round(time.perf_counter() - began, 3), flush=True)
        session = exercise(port, material["tls_ca"], password)
        logs = compose("logs", "--no-color", "web", "nginx", "worker")
        assert not any(v in logs for v in (*material.values(), password, *session, "test_admin"))
        print("TLS, session, scoped access and log checks passed", flush=True)


if __name__ == "__main__":
    main()
