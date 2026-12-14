from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
import os
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "container" / "Dockerfile"
ADAPTER = ROOT / "container" / "aisc-extensions-adapter"
MIRRORS_FILE = ROOT / "config" / "gh-mirrors.txt"

# b37: config/gh-mirrors.txt is the single source of truth for the pool.
EXPECTED_MIRRORS = [
    line.strip()
    for line in MIRRORS_FILE.read_text(encoding="utf-8").splitlines()
    if line.strip()
]

# Consumers that must read the shared file instead of hard-coding the pool.
# The Dockerfile is the one intentional literal: option (b) keeps its ARG for
# manual `docker build` and scripts/check-release-deps.sh, and
# test_dockerfile_declares_expanded_mirror_pool asserts it equals the file.
MIRROR_CONSUMERS = [
    ADAPTER,
    ROOT / "scripts" / "stage-cc-switch.sh",
    ROOT / "tools" / "stage-mihomo.sh",
    ROOT / "scripts" / "stage-npm.sh",
    ROOT / "scripts" / "stage_npm.py",
    ROOT / "scripts" / "check-release-deps.sh",
]


def _dockerfile_mirrors() -> list[str]:
    text = DOCKERFILE.read_text(encoding="utf-8")
    arg = re.search(r'ARG GH_MIRRORS="([^"]*)"', text)
    assert arg is not None
    return arg.group(1).split()


def _probe_script() -> str:
    """Extract the gh-mirror-probe RUN block as an executable shell script."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    marker = "RUN set -eu; \\\n    mkdir -p /opt/aisc;"
    start = text.index(marker)
    end = text.index("\n\n# ", start)
    block = text[start:end]
    # Keep Docker's backslash-newline continuations: they make the block a
    # single valid shell script (a bare newline before || is a dash syntax error).
    return block[len("RUN "):]


def _local_probe(script: str, root: Path, stub: Path) -> str:
    # Git Bash needs POSIX path separators and LF even on Windows checkouts.
    stub.write_bytes(stub.read_bytes().replace(b"\r\n", b"\n"))
    script = 'curl() { sh "$PROBE_STUB" "$@"; }\n' + script
    return script.replace("/opt/aisc", (root / "opt").as_posix())


class BuildNetworkContracts(unittest.TestCase):
    """D-26/D-27 (b36), b37: one mirror pool, read by every consumer."""

    def test_config_file_is_the_single_source(self):
        self.assertTrue(MIRRORS_FILE.is_file())
        self.assertTrue(EXPECTED_MIRRORS)
        self.assertEqual(EXPECTED_MIRRORS, list(dict.fromkeys(EXPECTED_MIRRORS)))
        for mirror in EXPECTED_MIRRORS:
            self.assertTrue(mirror.startswith("https://"), mirror)

    def test_dockerfile_declares_expanded_mirror_pool(self):
        # Option (b): the literal ARG is the only duplicate, and it must match
        # config/gh-mirrors.txt exactly (order included).
        self.assertEqual(_dockerfile_mirrors(), EXPECTED_MIRRORS)

    def test_adapter_loads_the_shared_mirror_pool(self):
        loader = SourceFileLoader("adapter_mirror_pool_check", str(ADAPTER))
        spec = spec_from_loader(loader.name, loader)
        assert spec is not None
        module = module_from_spec(spec)
        loader.exec_module(module)
        self.assertEqual(tuple(module._GIT_MIRRORS), tuple(EXPECTED_MIRRORS))

    def test_consumers_read_the_shared_mirror_file(self):
        for path in MIRROR_CONSUMERS:
            source = path.read_text(encoding="utf-8")
            self.assertIn("gh-mirrors.txt", source,
                          f"{path} must read config/gh-mirrors.txt")
            for mirror in EXPECTED_MIRRORS:
                # A bare substring check would false-positive on composite URLs
                # such as the cc-switch API fallback; hard-coded pool entries
                # always appear as a quoted value.
                self.assertNotIn(f'"{mirror}"', source,
                                 f"{path} hard-codes the mirror pool entry {mirror}")
                self.assertNotIn(f"'{mirror}'", source,
                                 f"{path} hard-codes the mirror pool entry {mirror}")

    def test_dockerfile_probes_every_source_at_build_time(self):
        dockerfile = DOCKERFILE.read_text(encoding="utf-8")
        self.assertIn("gh-mirror-probe", dockerfile)
        self.assertIn("/opt/aisc/gh-mirrors.healthy", dockerfile)
        self.assertIn("/opt/aisc/gh-mirrors.proxy", dockerfile)
        # The probe iterates the configured candidates (not a hard-coded pair).
        self.assertIn('for m in $candidates; do', dockerfile)

    def test_dockerfile_ships_the_mirror_file_to_the_runtime(self):
        dockerfile = DOCKERFILE.read_text(encoding="utf-8")
        self.assertIn("COPY config/gh-mirrors.txt /opt/aisc/gh-mirrors.txt", dockerfile)

    def test_probe_uses_the_target_arch_asset(self):
        script = _probe_script()
        # The probe asset must follow the build target (arm64 builds would get
        # a 404 from a hard-coded amd64 name and fail closed on every mirror).
        self.assertIn('probe_arch=', script)
        self.assertNotIn('mihomo-linux-amd64-', script)
        self.assertIn('mihomo-linux-${probe_arch}-', script)

    def test_probe_resolves_arm64_from_targetarch(self):
        script = _probe_script()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            requests = root / "requests.log"
            stub = bin_dir / "curl"
            stub.write_text(
                "#!/bin/sh\n"
                f'printf \'%s\\n\' "$*" >> "{requests.as_posix()}"\n'
                "exit 0\n",
                encoding="utf-8",
            )
            script = _local_probe(script, root, stub)
            env = {
                "PROBE_STUB": stub.as_posix(),
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                "GH_PROXY": "https://ok.example/",
                "USE_CN_MIRROR": "0",
                "MIHOMO_VERSION": "v1.19.33",
                "TARGETARCH": "arm64",
            }
            subprocess.run(["sh", "-c", script], check=True, env=env,
                           capture_output=True, text=True)
            self.assertIn("mihomo-linux-arm64-v1.19.33.gz", requests.read_text(encoding="utf-8"))

    def test_proxy_mode_never_falls_back_to_direct(self):
        dockerfile = DOCKERFILE.read_text(encoding="utf-8")
        # Legacy "mirrors then direct" loops silently bypass the proxy.
        self.assertNotIn('for m in $mirrors ""; do', dockerfile)
        self.assertNotIn('for m in $yazi_mirrors ""; do', dockerfile)
        # Every download segment selects the healthy proxy set in proxy mode
        # and only allows direct when the probe recorded proxy_mode=0.
        self.assertGreaterEqual(dockerfile.count("gh-mirrors.proxy"), 5)
        self.assertGreaterEqual(dockerfile.count('for m in "$@"; do'), 5)
        self.assertGreaterEqual(dockerfile.count('allow_direct=0'), 5)

    def test_probe_records_healthy_and_dead_sources(self):
        script = _probe_script()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            stub = bin_dir / "curl"
            # Succeed only for the "ok" mirror; everything else is dead.
            stub.write_text(
                "#!/bin/sh\n"
                "for arg in \"$@\"; do\n"
                "  case \"$arg\" in *ok.example*) exit 0;; esac\n"
                "done\n"
                "exit 22\n",
                encoding="utf-8",
            )
            script = _local_probe(script, root, stub)
            env = {
                "PROBE_STUB": stub.as_posix(),
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                "GH_PROXY": "https://ok.example/ https://dead.example/",
                "USE_CN_MIRROR": "0",
                "TARGETARCH": "amd64",
                "MIHOMO_VERSION": "v1.19.33",
            }
            subprocess.run(["sh", "-c", script], check=True, env=env,
                           capture_output=True, text=True)
            state = (root / "opt" / "gh-mirrors.proxy").read_text().strip()
            healthy = (root / "opt" / "gh-mirrors.healthy").read_text().split()
            self.assertEqual(state, "1")
            self.assertEqual(healthy, ["https://ok.example/"])

    def test_probe_direct_mode_marks_proxy_off(self):
        script = _probe_script()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            stub = bin_dir / "curl"
            stub.write_text("#!/bin/sh\nexit 22\n", encoding="utf-8")
            script = _local_probe(script, root, stub)
            env = {
                "PROBE_STUB": stub.as_posix(),
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                "GH_PROXY": "",
                "USE_CN_MIRROR": "0",
                "TARGETARCH": "amd64",
                "MIHOMO_VERSION": "v1.19.33",
            }
            subprocess.run(["sh", "-c", script], check=True, env=env,
                           capture_output=True, text=True)
            state = (root / "opt" / "gh-mirrors.proxy").read_text().strip()
            healthy = (root / "opt" / "gh-mirrors.healthy").read_text().split()
            self.assertEqual(state, "0")
            self.assertEqual(healthy, [])

    def test_staging_scripts_read_the_pool_and_try_direct_last(self):
        cc_switch = (ROOT / "scripts" / "stage-cc-switch.sh").read_text(encoding="utf-8")
        self.assertIn("gh-mirrors.txt", cc_switch)
        self.assertIn('mirrors.append("")', cc_switch)

        npm = (ROOT / "scripts" / "stage-npm.sh").read_text(encoding="utf-8")
        self.assertIn("gh-mirrors.txt", npm)
        self.assertIn('--github-mirror ""', npm)

        mihomo = (ROOT / "tools" / "stage-mihomo.sh").read_text(encoding="utf-8")
        self.assertIn("gh-mirrors.txt", mihomo)
        self.assertIn('for mirror in "${MIRRORS[@]}" ""', mihomo)

    def test_cc_switch_api_resolver_has_tested_mirror_fallback(self):
        resolver = (ROOT / "src" / "aisc" / "application" / "cc_switch_resolver.py").read_text(encoding="utf-8")
        self.assertIn('DEFAULT_API_MIRROR_PREFIX = "https://gh-proxy.com/"', resolver)
        self.assertIn("if self._api_base == DEFAULT_API_BASE:", resolver)


if __name__ == "__main__":
    unittest.main()
