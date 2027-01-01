"""Runs each managed app's backend for real, one container per app.

DockerRuntime is the production runtime. ProcessRuntime exists only so the whole flow can be tried on a host without Docker
(for example a small test server): it has NO isolation and refuses to run as root unless HOSTING_ALLOW_ROOT_PROCESS=1 is set.
Owners' keys are decrypted only here, at the moment an app starts, and are handed to the app as environment variables.
"""
import asyncio
import json
import os
import random
import re
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from llm_agent import admin_kit, autoadmin, content, designs, admin_session, datastore, readiness, runspec
from llm_agent.backups import Backups
from llm_agent.datastore import DataError

INNER_PORT = 8000
READY_SECONDS = 40
BASE_IMAGE = "python:3.12-slim"
NODE_IMAGE = "node:20-slim"
SERVE = "serve@14.2.4"          # serves a built JavaScript front end
NODE_SERVERS = ("express", "fastify", "koa", "@nestjs/core", "next", "nuxt", "@strapi/strapi")
UID = 10001


def app_limits(limits: "Limits"):
    """Resource limits for an app run as a plain process (no container to cap it): address space, open files, processes, file size, no core dumps.
    Not a replacement for Docker's memory and CPU caps, only a stop for the common runaway (a memory leak, a fork loop, an endless file)."""
    import resource
    mem = max(int(limits.memory_mb), 128) * 1024 * 1024

    def apply() -> None:
        for res, val in ((resource.RLIMIT_AS, mem * 4), (resource.RLIMIT_NOFILE, 2048), (resource.RLIMIT_NPROC, 512),
                         (resource.RLIMIT_FSIZE, 2 * 1024 ** 3), (resource.RLIMIT_CORE, 0)):
            try:
                resource.setrlimit(res, (val, val))
            except (ValueError, OSError):
                pass
    return apply


class HostingError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


Runner = Callable[..., Awaitable[Tuple[int, str]]]


async def run_cmd(argv: List[str], timeout: float = 120, input: Optional[bytes] = None) -> Tuple[int, str]:
    try:
        p = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.PIPE if input else asyncio.subprocess.DEVNULL,
                                                 stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(p.communicate(input), timeout)
        return p.returncode or 0, out.decode("utf-8", "replace")
    except FileNotFoundError:
        return 127, f"{argv[0]} is not installed"
    except asyncio.TimeoutError:
        p.kill()
        return 124, "timed out"


def scrub(text: str, values) -> str:
    """Replace any owner key that appears in text, longest first, so logs never reveal one."""
    for v in sorted({v for v in values if v and len(v) >= 4}, key=len, reverse=True):
        text = text.replace(v, "***")
    return text


def clean_requirements(text: str) -> str:
    """Only plain package lines: no pip options (--index-url, -e, -r, ...) in an owner's requirements.txt."""
    own = ("workbench-client", "workbench_client")        # the platform provides this as a file next to the app; it is not on PyPI
    keep = [l for l in text.splitlines() if l.strip() and not l.strip().startswith("-")
            and re.split(r"[=<>!~\[; ]", l.strip(), maxsplit=1)[0].lower() not in own]
    return "\n".join(keep) + "\n"


def dockerfile(start: str, has_reqs: bool) -> str:
    lines = [f"FROM {BASE_IMAGE}", f"RUN useradd -m -u {UID} app && mkdir /data && chown {UID} /data", "WORKDIR /app",
             "ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1"]
    if has_reqs:
        lines += ["COPY requirements.txt .", "RUN pip install -r requirements.txt"]
    lines += ["COPY . .", f"USER {UID}", f"ENV PORT={INNER_PORT} DATA_DIR=/data", f"CMD {json.dumps(['sh', '-c', start])}"]
    return "\n".join(lines) + "\n"


def node_plan(files: Dict[str, bytes]) -> Optional[Dict[str, Any]]:
    """How to run a JavaScript project, or None when it is a Python one (run.json with a start, or app.py / main.py / server.py, wins).
    {"kind": "static", "build": True}  a front end (React, Vue, Svelte...) built with npm and served as files
    {"kind": "server", "build": bool}  an Express / Next-style server started with npm start"""
    if "package.json" not in files or any(n in files for n in ("app.py", "main.py", "server.py", "manage.py")):
        return None
    try:
        pkg = json.loads(files["package.json"].decode("utf-8", "replace"))
        scripts, deps = (pkg.get("scripts") or {}), {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    except (ValueError, AttributeError):
        return None
    if not isinstance(scripts, dict):
        return None
    build = isinstance(scripts.get("build"), str)
    if any(d in deps for d in NODE_SERVERS) and isinstance(scripts.get("start"), str):
        return {"kind": "server", "build": build, "start": "npm start"}
    if build:
        return {"kind": "static", "build": True, "start": f"serve -s /site -l {INNER_PORT}"}
    return {"kind": "server", "build": False, "start": "npm start"} if isinstance(scripts.get("start"), str) else None


def node_dockerfile(plan: Dict[str, Any], lockfile: bool) -> str:
    """Packages install with their install scripts switched off (a downloaded project's own scripts never run during the build)."""
    install = "npm ci --ignore-scripts" if lockfile else "npm install --ignore-scripts --no-audit --no-fund"
    if plan["kind"] == "static":
        return "\n".join([f"FROM {NODE_IMAGE} AS build", "WORKDIR /app", "COPY package*.json ./", f"RUN {install}", "COPY . .", "RUN npm run build",
                          "RUN for d in dist build out public; do if [ -d \"$d\" ]; then cp -r \"$d\" /site && break; fi; done; test -d /site",
                          f"FROM {NODE_IMAGE}", f"RUN npm install -g {SERVE} --ignore-scripts --no-audit --no-fund && useradd -m -u {UID} app && mkdir /data && chown {UID} /data",
                          "COPY --from=build /site /site", f"USER {UID}", f"ENV PORT={INNER_PORT} DATA_DIR=/data NODE_ENV=production",
                          f"CMD {json.dumps(['sh', '-c', plan['start']])}"]) + "\n"
    lines = [f"FROM {NODE_IMAGE}", f"RUN useradd -m -u {UID} app && mkdir /data && chown {UID} /data", "WORKDIR /app", "COPY package*.json ./", f"RUN {install}",
             "COPY . ."] + (["RUN npm run build"] if plan["build"] else []) + [f"RUN chown -R {UID} /app", f"USER {UID}", f"ENV PORT={INNER_PORT} DATA_DIR=/data NODE_ENV=production",
                                                                                f"CMD {json.dumps(['sh', '-c', plan['start']])}"]
    return "\n".join(lines) + "\n"


class Limits:
    def __init__(self, memory_mb: int, cpus: float, network: str = ""):
        self.memory_mb, self.cpus, self.network = memory_mb, cpus, network


# ---------------------------------------------------------------------------------------------------- docker
class DockerRuntime:
    name = "docker"

    def __init__(self, root: Path, runner: Runner = run_cmd):
        self.root, self.run = root, runner

    @staticmethod
    def cname(app_id: str) -> str:
        return f"wb-app-{app_id}"

    async def available(self) -> Tuple[bool, str]:
        rc, out = await self.run(["docker", "info", "--format", "{{.ServerVersion}}"], 15)
        return (True, "") if rc == 0 else (False, "Docker is not running on this server, so apps cannot be hosted.")

    async def deploy(self, app_id: str, files: Dict[str, bytes], start: str, rev: int) -> str:
        src = self.root / app_id / "src"
        shutil.rmtree(src, ignore_errors=True)
        for path, body in files.items():
            target = src / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(clean_requirements(body.decode("utf-8", "replace")).encode() if path == "requirements.txt" else body)
        plan = node_plan(files)
        (src / "Dockerfile").write_text(node_dockerfile(plan, "package-lock.json" in files) if plan else dockerfile(start, "requirements.txt" in files))
        (src / ".dockerignore").write_text(".env*\n*.pem\n*.key\n")
        image = f"wb-app-{app_id}:{rev}"
        rc, out = await self.run(["docker", "build", "-t", image, "--label", f"wb.app={app_id}", str(src)], 900)
        shutil.rmtree(src, ignore_errors=True)
        if rc != 0:
            raise HostingError("The app could not be built: " + out[-600:])
        return image

    async def start(self, app_id: str, image: str, port: int, env: Dict[str, str], limits: Limits) -> None:
        await self.stop(app_id, remove=True)
        d = self.root / app_id
        d.mkdir(parents=True, exist_ok=True)
        fd, envfile = tempfile.mkstemp(dir=d, prefix="env-")             # 0600; deleted as soon as docker has read it
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write("".join(f"{k}={v}\n" for k, v in env.items() if "\n" not in v and "\r" not in v))
            argv = ["docker", "run", "-d", "--name", self.cname(app_id), "--label", f"wb.app={app_id}",
                    "--read-only", "--tmpfs", "/tmp:rw,size=64m,nosuid", "-v", f"wb-data-{app_id}:/data",
                    "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", str(UID),
                    "--pids-limit", "128", "--memory", f"{limits.memory_mb}m", "--memory-swap", f"{limits.memory_mb}m", "--cpus", str(limits.cpus),
                    "--restart", "on-failure:3", "-p", f"127.0.0.1:{port}:{INNER_PORT}", "--env-file", envfile]
            if limits.network:
                argv += ["--network", limits.network]
            rc, out = await self.run(argv + [image], 60)
        finally:
            try:
                os.unlink(envfile)
            except OSError:
                pass
        if rc != 0:
            raise HostingError("The app could not be started: " + out[-400:])

    async def stop(self, app_id: str, remove: bool = False) -> None:
        await self.run(["docker", "stop", "-t", "5", self.cname(app_id)], 30)
        if remove:
            await self.run(["docker", "rm", "-f", self.cname(app_id)], 30)

    async def tool(self, app_id: str, payload: bytes) -> Tuple[int, str]:
        """Run the automatic-admin helper inside the running app container (its data is the /data volume)."""
        return await self.run(["docker", "exec", "-i", self.cname(app_id), "python", "/app/wb_autoadmin.py", "/data"], 20, input=payload)

    async def state(self, app_id: str) -> str:
        rc, out = await self.run(["docker", "inspect", "-f", "{{.State.Status}}", self.cname(app_id)], 15)
        return "missing" if rc != 0 else ("running" if out.strip() == "running" else "stopped")

    async def logs(self, app_id: str, lines: int = 200) -> str:
        rc, out = await self.run(["docker", "logs", "--tail", str(lines), self.cname(app_id)], 20)
        return out

    async def remove(self, app_id: str) -> None:
        await self.stop(app_id, remove=True)
        await self.run(["docker", "volume", "rm", "-f", f"wb-data-{app_id}"], 30)
        rc, out = await self.run(["docker", "images", "-q", "--filter", f"label=wb.app={app_id}"], 15)
        for img in out.split():
            await self.run(["docker", "rmi", "-f", img], 30)
        shutil.rmtree(self.root / app_id, ignore_errors=True)


# ---------------------------------------------------------------------------------------------------- process (testing only)
class ProcessRuntime:
    name = "process"

    def __init__(self, root: Path):
        self.root, self.procs = root, {}

    async def available(self) -> Tuple[bool, str]:
        if hasattr(os, "geteuid") and os.geteuid() == 0 and os.environ.get("HOSTING_ALLOW_ROOT_PROCESS") != "1":
            return False, "Process hosting is for testing and will not run as root. Use Docker, or set HOSTING_ALLOW_ROOT_PROCESS=1 on a throw-away test server."
        return True, ""

    async def deploy(self, app_id: str, files: Dict[str, bytes], start: str, rev: int) -> str:
        base = self.root / app_id
        await self.stop(app_id)
        shutil.rmtree(base / "src", ignore_errors=True)
        for path, body in files.items():
            target = base / "src" / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(clean_requirements(body.decode("utf-8", "replace")).encode() if path == "requirements.txt" else body)
        (base / "data").mkdir(exist_ok=True)
        (base / "start").write_text(start)
        if "requirements.txt" in files:
            venv = base / "venv"
            rc, out = await run_cmd([sys.executable, "-m", "venv", str(venv)], 120)
            if rc == 0:
                rc, out = await run_cmd([str(venv / "bin" / "pip"), "install", "-q", "-r", str(base / "src" / "requirements.txt")], 600)
            if rc != 0:
                raise HostingError("The app's packages could not be installed: " + out[-600:])
        return f"process:{rev}"

    async def start(self, app_id: str, image: str, port: int, env: Dict[str, str], limits: Limits) -> None:
        await self.stop(app_id)
        base = self.root / app_id
        venv_bin = base / "venv" / "bin"
        path = f"{venv_bin}:{os.defpath}" if venv_bin.is_dir() else os.defpath
        full = {"PATH": path, "HOME": str(base / "data"), "LANG": "C.UTF-8", **env, "PORT": str(port), "DATA_DIR": str(base / "data"), "PYTHONUNBUFFERED": "1"}
        self.trim_log(app_id)
        log = open(base / "app.log", "ab")
        self.procs[app_id] = await asyncio.create_subprocess_exec("sh", "-c", (base / "start").read_text(), cwd=base / "src", env=full,
                                                                  stdin=asyncio.subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                                                                  preexec_fn=app_limits(limits))
        log.close()

    def trim_log(self, app_id: str, keep: int = 1_000_000, over: int = 20_000_000) -> bool:
        """A chatty app must not fill the disk: past `over` bytes keep the last `keep` and drop the rest (the app keeps writing to the same file)."""
        f = self.root / app_id / "app.log"
        try:
            if f.stat().st_size <= over:
                return False
            with open(f, "r+b") as h:
                h.seek(-keep, os.SEEK_END)
                tail = h.read()
                h.seek(0)
                h.write(tail)
                h.truncate(len(tail))
            return True
        except OSError:
            return False

    async def tool(self, app_id: str, payload: bytes) -> Tuple[int, str]:
        """Run the automatic-admin helper (autoadmin.py) against the app's data folder on disk."""
        base = self.root / app_id
        return await run_cmd([sys.executable, str(base / "src" / "wb_autoadmin.py"), str(base / "data")], 20, input=payload)

    async def stop(self, app_id: str, remove: bool = False) -> None:
        p = self.procs.pop(app_id, None)
        if p and p.returncode is None:
            try:
                os.killpg(p.pid, 15)
                await asyncio.wait_for(p.wait(), 5)
            except (ProcessLookupError, asyncio.TimeoutError):
                try:
                    os.killpg(p.pid, 9)
                except ProcessLookupError:
                    pass

    async def state(self, app_id: str) -> str:
        p = self.procs.get(app_id)
        return "missing" if p is None else ("running" if p.returncode is None else "stopped")

    async def logs(self, app_id: str, lines: int = 200) -> str:
        try:
            return "\n".join((self.root / app_id / "app.log").read_text("utf-8", "replace").splitlines()[-lines:])
        except OSError:
            return ""

    async def remove(self, app_id: str) -> None:
        await self.stop(app_id)
        shutil.rmtree(self.root / app_id, ignore_errors=True)


# ---------------------------------------------------------------------------------------------------- manager
def free_port(taken=()) -> int:
    for _ in range(50):
        p = random.randint(30000, 39999)
        if p in taken:
            continue
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    raise HostingError("No free port on this server.", 503)


async def wait_ready(port: int, seconds: float = READY_SECONDS, alive: Optional[Callable[[], Awaitable[bool]]] = None) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 1)
            w.close()
            return True
        except (OSError, asyncio.TimeoutError):
            if alive and not await alive():
                return False
            await asyncio.sleep(0.4)
    return False


class HostingManager:
    def __init__(self, db, app_secrets, settings, root: Path, runtime: Optional[Any] = None, clock=time.time, runner: Runner = run_cmd):
        self.db, self.secrets, self.settings, self.root, self.clock = db, app_secrets, settings, root, clock
        self.backups = Backups(root.parent / "backups", runner, clock)
        self.designs = designs.DesignStore(db)
        self.content = content.ContentStore(db)
        self.media = root.parent / "app_media"                       # pictures and videos the owner uploads in the admin dashboard (admin_kit.py)
        self._runtime, self._forced = runtime, runtime is not None
        self.locks: Dict[str, asyncio.Lock] = {}
        self.touched: Dict[str, float] = {}

    @property
    def cfg(self):
        return self.settings.effective

    def runtime(self):
        if self._forced:
            return self._runtime
        kind = self.cfg.hosting_runtime
        if kind == "off":
            return None
        if self._runtime is None or self._runtime.name != kind:
            self._runtime = DockerRuntime(self.root) if kind == "docker" else ProcessRuntime(self.root)
        return self._runtime

    def limits(self) -> Limits:
        return Limits(self.cfg.hosting_memory_mb, self.cfg.hosting_cpus, self.cfg.hosting_network)

    async def available(self) -> Tuple[bool, str]:
        rt = self.runtime()
        if rt is None:
            return False, "Hosting apps is switched off on this server. The administrator can turn it on under Admin > Limits."
        return await rt.available()

    def lock(self, app_id: str) -> asyncio.Lock:
        return self.locks.setdefault(app_id, asyncio.Lock())

    async def row(self, app_id: str) -> Optional[Dict[str, Any]]:
        r = await self.db.fetchone("SELECT * FROM hosted_apps WHERE app_id=?", (app_id,))
        return dict(r) if r else None

    async def deployed_digest(self, app_id: str) -> str:
        row = await self.row(app_id)
        return str((row or {}).get("deployed_digest") or "")

    async def set_deployed_digest(self, app_id: str, digest: str) -> None:
        await self.db.execute("UPDATE hosted_apps SET deployed_digest=? WHERE app_id=?", (digest, app_id))

    async def info(self, app_id: str) -> Dict[str, Any]:
        ok, reason = await self.available()
        row = await self.row(app_id)
        state = "not deployed"
        if row and row["image"]:
            rt = self.runtime()
            live = await rt.state(app_id) if rt else "missing"
            state = "running" if live == "running" else {"sleeping": "sleeping", "stopped": "stopped"}.get(row["desired"], "stopped")
            if row["last_error"] and live != "running" and row["desired"] == "running":
                state = "failed"
        return {"available": ok, "reason": reason, "state": state, "data_mode": (row or {}).get("data_mode", "local"), "data": await self.data_view(app_id),
                "deployed_at": (row or {}).get("deployed_at", 0), "last_started": (row or {}).get("last_started", 0), "error": (row or {}).get("last_error", ""),
                "vault": self.secrets.vault.available(), "vault_problem": self.secrets.vault.problem(), "isolation": (self.runtime().name if self.runtime() else None),
                "memory_mb": self.cfg.hosting_memory_mb, "idle_minutes": self.cfg.hosting_idle_minutes}

    async def set_data_mode(self, app_id: str, mode: str) -> None:
        if mode not in ("local", "provider"):
            raise HostingError("Choose a local database or your own provider.")
        await self.db.execute("INSERT INTO hosted_apps(app_id, data_mode) VALUES (?,?) ON CONFLICT(app_id) DO UPDATE SET data_mode=excluded.data_mode", (app_id, mode))

    # ---- where the app's data lives ----
    async def data_view(self, app_id: str) -> Dict[str, Any]:
        row = await self.row(app_id) or {}
        have = {n["name"] for n in await self.secrets.names(app_id)}
        engine = row.get("data_engine", "sqlite")
        return {"mode": row.get("data_mode", "local"), "engine": engine, "provider": row.get("data_provider", ""), "configured": bool(row.get("data_configured")),
                "has_address": datastore.secret_name(engine) in have, **datastore.options()}

    async def data_problem(self, app_id: str) -> str:
        """Why the app cannot start yet because of its data settings ('' when fine)."""
        row = await self.row(app_id)
        if not row or row["data_mode"] != datastore.PROVIDER:
            return ""
        if datastore.secret_name(row["data_engine"]) not in {n["name"] for n in await self.secrets.names(app_id)}:
            return "This app saves its data in your own online database, but no address is saved yet. Add it under “Where your app's data lives”, then try again."
        return ""

    async def configure_data(self, app_id: str, mode: str, engine: str, provider: str = "", value: str = "") -> Dict[str, Any]:
        value = (value or "").strip()
        try:
            datastore.check_engine(engine, mode)
            if mode == datastore.PROVIDER and value:
                result = await datastore.test(engine, value)
                if not result["ok"]:
                    raise DataError(result["message"])
            elif mode == datastore.PROVIDER and datastore.secret_name(engine) not in {n["name"] for n in await self.secrets.names(app_id)}:
                raise DataError("Paste the database address first.")
        except DataError as e:
            raise HostingError(str(e))
        async with self.lock(app_id):
            before = await self.row(app_id)
            name = datastore.secret_name(engine)
            if mode == datastore.PROVIDER and value:
                await self.secrets.set(app_id, name, value)
            elif mode == datastore.LOCAL and name in await self.secrets.plain(app_id):
                await self.secrets.delete(app_id, name)              # a provider address left over from before would override the local file
            await self.db.execute("INSERT INTO hosted_apps(app_id, data_mode, data_engine, data_provider, data_configured) VALUES (?,?,?,?,1) "
                                  "ON CONFLICT(app_id) DO UPDATE SET data_mode=excluded.data_mode, data_engine=excluded.data_engine, "
                                  "data_provider=excluded.data_provider, data_configured=1", (app_id, mode, engine, provider[:30]))
        changed = bool(before and before["data_configured"] and (before["data_mode"], before["data_engine"]) != (mode, engine))
        return {"restart_needed": True, "changed": changed,
                "note": "Existing data is not copied to the new place. Make a backup first if you need it, and the app starts empty there." if changed else ""}

    async def apply_choice(self, app_id: str, choice: Dict[str, str]) -> bool:
        """The choice made in the chat (data.json in the project), used only while the owner has not chosen in Manage app."""
        row = await self.row(app_id)
        if not choice or (row and row["data_configured"]):
            return False
        await self.db.execute("INSERT INTO hosted_apps(app_id, data_mode, data_engine, data_provider, data_configured) VALUES (?,?,?,?,1) "
                              "ON CONFLICT(app_id) DO UPDATE SET data_mode=excluded.data_mode, data_engine=excluded.data_engine, data_provider=excluded.data_provider, data_configured=1",
                              (app_id, choice["mode"], choice["engine"], choice.get("provider", "")))
        return True

    async def _data_env(self, app_id: str, row: Dict[str, Any], env: Dict[str, str]) -> Dict[str, str]:
        env, engine = dict(env), row["data_engine"]
        env["DATABASE_ENGINE"] = engine
        if row["data_mode"] != datastore.LOCAL:
            return env
        env["DATABASE_URL"] = "sqlite:////data/app.db"                  # on our server the data is one .db file in the app's private data folder
        return env

    # ---- the app's own admin pages ----
    async def admin_paths(self, app_id: str) -> List[str]:
        row = await self.row(app_id)
        try:
            return admin_session.clean_paths(json.loads((row or {}).get("admin_paths") or "[]"))
        except ValueError:
            return list(admin_session.DEFAULT_PATHS)

    async def set_admin_paths(self, app_id: str, raw: bytes) -> List[str]:
        """admin.json in the project: {"paths": ["/admin", "/dashboard"]}. '/admin' is always protected."""
        try:
            data = json.loads((raw or b"{}").decode("utf-8", "replace")[:2000])
            listed = data.get("paths", []) if isinstance(data, dict) else []
        except ValueError:
            listed = []
        paths = admin_session.clean_paths(listed)
        await self.db.execute("INSERT INTO hosted_apps(app_id, admin_paths) VALUES (?,?) ON CONFLICT(app_id) DO UPDATE SET admin_paths=excluded.admin_paths", (app_id, json.dumps(paths)))
        return paths

    async def admin_schema(self, app_id: str) -> Dict[str, Any]:
        row = await self.row(app_id)
        try:
            return json.loads((row or {}).get("admin_schema") or "{}")
        except ValueError:
            return {}

    ADMIN_ROUTE = re.compile(r"""(?:(?:route|get|post|put|patch|delete|use|all|add_url_rule|path|re_path|mount|Route|Mount|Handle|HandleFunc)\s*\(\s*[rbfu]*["'`]/?admin(?:-api)?(?:["'`/?<:{(]|$)"""
                             r"""|(?:==|!=|startswith\(|\bin\b)\s*\(?\s*[rbfu]*["']/admin(?:-api)?(?:["'/?]))""", re.I)      # also a hand-written handler: path == "/admin", path.startswith("/admin")

    @classmethod
    def defines_admin(cls, files: Dict[str, bytes]) -> bool:
        """Does the app serve admin pages or an admin API of its own: an admin.json, or a route at /admin or /admin-api?
        A role called "admin" and a protected /api/admin/... API are not a dashboard: nearly every shop has those."""
        if "admin.json" in files:
            return True
        for name, body in files.items():
            if name.endswith((".py", ".js", ".ts", ".go", ".rb", ".php")) and name != "wb_autoadmin.py" and cls.ADMIN_ROUTE.search(body[:400_000].decode("utf-8", "replace")):
                return True
        return False

    @classmethod
    def wants_auto(cls, files: Dict[str, bytes]) -> bool:
        """A Python app with no admin pages of its own: the platform builds the admin from its data."""
        return any(n.endswith(".py") for n in files) and not cls.defines_admin(files)

    async def auto_call(self, app_id: str, op: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        """One operation of the automatic admin, run next to the app's data. (status, answer)."""
        rt = self.runtime()
        if rt is None:
            return 409, {"error": "The app is not hosted."}
        if rt.name == "docker" and await rt.state(app_id) != "running":
            return 409, {"error": "The app is not running. Deploy it first, then open the admin again."}
        rc, out = await rt.tool(app_id, json.dumps(op).encode())
        for line in reversed(out.strip().splitlines()):
            try:
                got = json.loads(line)
                return int(got["status"]), got["body"]
            except (ValueError, KeyError, TypeError):
                continue
        return 502, {"error": "The automatic admin could not read the app's data. " + out.strip()[-160:]}

    async def dash_schema(self, app_id: str) -> Dict[str, Any]:
        """What the dashboard draws: admin.json's lists, or, for an app that only has screens, a dashboard with no lists (Preview only)."""
        schema = await self.admin_schema(app_id)
        if schema.get("auto"):
            status, body = await self.auto_call(app_id, {"action": "schema"})
            return {**schema, "collections": body.get("collections", []) if status == 200 else [], "notes": body.get("notes", []) if status == 200 else []}
        if schema:
            return schema
        if await self.db.fetchone("SELECT 1 FROM app_designs WHERE app_id=?", (app_id,)):
            return {"title": "", "collections": []}
        return {}

    async def review(self, app_id: str) -> bool:
        row = await self.row(app_id)
        return bool((row or {}).get("review_mode"))

    async def set_review(self, app_id: str, on: bool) -> None:
        await self.db.execute("UPDATE hosted_apps SET review_mode=? WHERE app_id=?", (1 if on else 0, app_id))

    async def set_admin_schema(self, app_id: str, raw: bytes) -> Dict[str, Any]:
        schema = admin_kit.parse(raw)
        await self.db.execute("INSERT INTO hosted_apps(app_id, admin_schema) VALUES (?,?) ON CONFLICT(app_id) DO UPDATE SET admin_schema=excluded.admin_schema", (app_id, json.dumps(schema) if schema else ""))
        return schema

    # ---- backups ----
    async def _backup_plan(self, app_id: str) -> Tuple[Dict[str, str], List[str]]:
        rt, row = self.runtime(), await self.row(app_id)
        if rt is None or rt.name != "docker":
            raise HostingError("Backups need Docker on this server.", 503)
        if not row or not row["image"]:
            raise HostingError("Deploy the app first.", 409)
        return {"data": f"wb-data-{app_id}"}, [f"wb-app-{app_id}"]

    def _process_data(self, app_id: str) -> Optional[Path]:
        """The data folder of an app run as a plain process (no Docker), else None."""
        rt = self.runtime()
        return rt.root / app_id / "data" if rt is not None and rt.name == "process" else None

    async def _process_backup(self, app_id: str, data: Path) -> Dict[str, Any]:
        """Same idea as the Docker backup: stop the app for a moment so SQLite files are consistent, pack its data folder, start it again."""
        import tarfile
        row = await self.row(app_id)
        if not row or not row["image"]:
            raise HostingError("Deploy the app first.", 409)
        rt = self.runtime()
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(self.clock()))
        dest = self.backups.dir(app_id)
        dest.mkdir(parents=True, exist_ok=True)
        name = f"{stamp}-data.tgz"

        def pack() -> bool:
            if not data.is_dir() or not any(data.iterdir()):
                return False
            with tarfile.open(dest / name, "w:gz") as t:
                t.add(data, arcname=".")
            return True
        async with self.lock(app_id):
            was_running = await rt.state(app_id) == "running"
            if was_running:
                await rt.stop(app_id)
            try:
                made = await asyncio.to_thread(pack)
            finally:
                if was_running:
                    await self._start_locked(app_id)
        if not made:
            raise HostingError("There is no saved data to back up yet. Deploy and use the app first.", 409)
        self.backups.prune(app_id)
        return {"name": stamp, "files": [name]}

    async def _process_restore(self, app_id: str, name: str, data: Path) -> List[str]:
        import tarfile
        from llm_agent.backups import NAME
        f = self.backups.dir(app_id) / f"{name}-data.tgz"
        if not NAME.match(name or "") or not f.is_file():
            raise HostingError("That backup no longer exists.", 404)
        rt = self.runtime()

        def put() -> None:
            for child in list(data.iterdir()) if data.is_dir() else []:
                shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink()
            data.mkdir(parents=True, exist_ok=True)
            with tarfile.open(f, "r:gz") as t:
                t.extractall(data, filter="data")                      # refuses paths outside the folder, links to elsewhere, special files
        async with self.lock(app_id):
            was_running = await rt.state(app_id) == "running"
            if was_running:
                await rt.stop(app_id)
            try:
                await asyncio.to_thread(put)
            finally:
                if was_running:
                    await self._start_locked(app_id)
        return ["data"]

    async def backup_create(self, app_id: str) -> Dict[str, Any]:
        if (data := self._process_data(app_id)) is not None:
            return await self._process_backup(app_id, data)
        vols, boxes = await self._backup_plan(app_id)
        try:
            async with self.lock(app_id):
                made = await self.backups.create(app_id, vols, boxes)
        except DataError as e:
            raise HostingError(str(e), 502)
        self.backups.prune(app_id)
        return made

    async def backup_restore(self, app_id: str, name: str) -> List[str]:
        if (data := self._process_data(app_id)) is not None:
            return await self._process_restore(app_id, name, data)
        vols, boxes = await self._backup_plan(app_id)
        try:
            async with self.lock(app_id):
                return await self.backups.restore(app_id, name, vols, boxes)
        except DataError as e:
            raise HostingError(str(e), 502)

    async def backup_all(self) -> int:
        """The daily run: every deployed app that keeps its data here. One app failing never stops the others."""
        done = 0
        for r in await self.db.fetchall("SELECT app_id FROM hosted_apps WHERE image<>''"):
            try:
                await self.backup_create(r["app_id"])
                done += 1
            except HostingError:
                pass
        return done

    async def deploy(self, app_id: str, files: Dict[str, bytes]) -> None:
        rt0 = self.runtime()
        plan = node_plan(files)
        ready = readiness.check(files, node_ok=bool(rt0 and rt0.name == "docker"))
        if not ready["ready"]:
            raise HostingError("The project is not ready to host yet. " + " ".join(f"({i}) {m}" for i, m in enumerate(ready["missing"], 1)), 409)
        ok, reason = await self.available()
        if not ok:
            raise HostingError(reason, 503)
        if plan and (rt0 is None or rt0.name != "docker"):
            raise HostingError("JavaScript apps are built and run in Docker, which this server is not using.", 503)
        try:
            start = plan["start"] if plan else runspec.parse_start(files.get("run.json", b"").decode("utf-8", "replace") or None, files.keys())
        except ValueError as e:
            raise HostingError(str(e))
        await self.apply_choice(app_id, datastore.read_choice(files.get("data.json", b"")))
        await self.set_admin_paths(app_id, files.get("admin.json", b""))
        await self.set_admin_schema(app_id, files.get("admin.json", b""))
        if not (await self.admin_schema(app_id)).get("collections") and self.wants_auto(files):
            files = {**files, "wb_autoadmin.py": Path(autoadmin.__file__).read_bytes()}
            await self.db.execute("UPDATE hosted_apps SET admin_schema=? WHERE app_id=?", (json.dumps({"title": "", "collections": [], "auto": True}), app_id))
        await self.content.seed(app_id, await self.admin_schema(app_id), files.get("content.seed.json", b""))
        for platform in designs.PLATFORMS:
            await self.designs.seed(app_id, platform, files.get(f"ui.{platform}.json", b""))
        await self.designs.publish(app_id)                          # screens belong to the Managers' designs and the assistant: an Update puts them live (the owner edits content only)
        if problem := await self.data_problem(app_id):
            raise HostingError(problem, 409)
        async with self.lock(app_id):
            row = await self.row(app_id)
            rev = int(self.clock())
            image = await self.runtime().deploy(app_id, files, start, rev)
            await self.db.execute("INSERT INTO hosted_apps(app_id, image, deployed_at, last_error) VALUES (?,?,?, '') "
                                  "ON CONFLICT(app_id) DO UPDATE SET image=excluded.image, deployed_at=excluded.deployed_at, last_error=''", (app_id, image, self.clock()))
            old = (row or {}).get("image")
            await self._start_locked(app_id)
            if old and old != image and self.runtime().name == "docker":
                await run_cmd(["docker", "rmi", old], 30)

    async def _running_count(self) -> int:
        rt = self.runtime()
        rows = await self.db.fetchall("SELECT app_id FROM hosted_apps WHERE desired='running'")
        return sum([1 for r in rows if rt and await rt.state(r["app_id"]) == "running"])

    async def _start_locked(self, app_id: str) -> None:
        rt, row = self.runtime(), await self.row(app_id)
        if rt is None or not row or not row["image"]:
            raise HostingError("Deploy the app first.", 409)
        if await rt.state(app_id) != "running" and await self._running_count() >= self.cfg.hosting_max_running:
            raise HostingError("This server is running the most apps it allows. Try again later.", 503)
        taken = {r["host_port"] for r in await self.db.fetchall("SELECT host_port FROM hosted_apps")}
        port = free_port(taken)
        if problem := await self.data_problem(app_id):
            raise HostingError(problem, 409)
        env = await self._data_env(app_id, row, await self.secrets.plain(app_id))
        await rt.start(app_id, row["image"], port, env, self.limits())
        alive = (lambda: self._alive(app_id))
        if not await wait_ready(port, alive=alive):
            logs = scrub(await rt.logs(app_id, 30), env.values())
            await rt.stop(app_id)
            await self.db.execute("UPDATE hosted_apps SET desired='running', last_error=? WHERE app_id=?", ("The app did not start. " + logs[-500:], app_id))
            raise HostingError("The app did not start. It must listen on 0.0.0.0 at the PORT environment variable. Last lines of its log: " + (logs.strip()[-400:] or "(empty)"), 502)
        await self.db.execute("UPDATE hosted_apps SET desired='running', host_port=?, last_started=?, last_used=?, last_error='' WHERE app_id=?",
                              (port, self.clock(), self.clock(), app_id))

    async def _alive(self, app_id: str) -> bool:
        return await self.runtime().state(app_id) == "running"

    async def start(self, app_id: str) -> None:
        ok, reason = await self.available()
        if not ok:
            raise HostingError(reason, 503)
        async with self.lock(app_id):
            await self._start_locked(app_id)

    async def stop(self, app_id: str, sleeping: bool = False) -> None:
        """sleeping=True: stopped to save memory, wakes on the next visit. Otherwise stopped on purpose and stays stopped."""
        rt = self.runtime()
        async with self.lock(app_id):
            if rt:
                await rt.stop(app_id)
            await self.db.execute("UPDATE hosted_apps SET desired=? WHERE app_id=?", ("sleeping" if sleeping else "stopped", app_id))

    async def restart(self, app_id: str) -> None:
        await self.start(app_id)

    async def endpoint(self, app_id: str) -> Optional[int]:
        """Port to proxy a visitor's request to, waking a sleeping app first. None when the app is not hosted."""
        row = await self.row(app_id)
        if not row or not row["image"]:
            return None
        rt = self.runtime()
        if rt is None:
            return None
        now = self.clock()
        if self.touched.get(app_id, 0) + 60 < now:
            self.touched[app_id] = now
            await self.db.execute("UPDATE hosted_apps SET last_used=? WHERE app_id=?", (now, app_id))
        if row["desired"] == "stopped":                                    # the owner stopped it on purpose (idle apps are "sleeping")
            return None
        if row["desired"] == "running" and row["host_port"] and await rt.state(app_id) == "running":
            return row["host_port"]
        await self.start(app_id)
        return (await self.row(app_id))["host_port"]

    async def logs(self, app_id: str, lines: int = 200) -> str:
        rt = self.runtime()
        if rt is None:
            return ""
        values = (await self.secrets.plain(app_id)).values()
        return scrub(await rt.logs(app_id, lines), values)

    async def reap(self) -> int:
        """Keep chatty apps' logs small, then stop apps nobody has used for hosting_idle_minutes."""
        rt0 = self.runtime()
        if rt0 is None:
            return 0
        if hasattr(rt0, "trim_log"):
            for r in await self.db.fetchall("SELECT app_id FROM hosted_apps WHERE image<>''"):
                rt0.trim_log(r["app_id"])
        minutes = self.cfg.hosting_idle_minutes
        if not minutes:
            return 0
        rows = await self.db.fetchall("SELECT app_id FROM hosted_apps WHERE desired='running' AND last_used<?", (self.clock() - minutes * 60,))
        for r in rows:
            await self.stop(r["app_id"], sleeping=True)
        return len(rows)

    async def reconcile(self) -> None:
        """After a server restart: start again whatever should be running and is not."""
        rt = self.runtime()
        if rt is None or not (await rt.available())[0]:
            return
        for r in await self.db.fetchall("SELECT app_id FROM hosted_apps WHERE desired='running' AND image<>''"):
            if await rt.state(r["app_id"]) != "running":
                try:
                    await self.start(r["app_id"])
                except HostingError:
                    pass

    async def remove(self, app_id: str) -> None:
        rt = self.runtime()
        async with self.lock(app_id):
            if rt:
                await rt.remove(app_id)
            self.backups.delete_app(app_id)
            shutil.rmtree(self.media / app_id, ignore_errors=True)
            await self.db.execute("DELETE FROM hosted_apps WHERE app_id=?", (app_id,))
            await self.designs.delete_app(app_id)
            await self.content.delete_app(app_id)
        await self.secrets.delete_app(app_id)

    async def stop_all(self) -> None:
        for r in await self.db.fetchall("SELECT app_id FROM hosted_apps WHERE desired='running'"):
            rt = self.runtime()
            if rt and rt.name == "process":
                await rt.stop(r["app_id"])
