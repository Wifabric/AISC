from pathlib import Path
import os
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "container" / "Dockerfile"
ADAPTER = ROOT / "container" / "aisc-extensions-adapter"

# D-27 (b36): the shared backup pool. Keep Dockerfile / adapter in lockstep.
EXPECTED_MIRRORS = [
    "https://ghfast.top/",
    "https://gh-proxy.com/",
    "https://github.moeyy.xyz/",
    "https://ghproxy.net/",
    "https://mirror.ghproxy.com/",
    "https://ghproxy.cfd/",
    "https://gh.llkk.cc/",
    "https://ghproxy.cc/",
    "https://ghp.ci/",
    "https://gh-proxy.top/",
]


def _dockerfile_mirrors() -> list[str]:
    text = DOCKERFILE.read_text(encoding="utf-8")
    arg = re.search(r'ARG GH_MIRRORS="([^"]*)"', text)
    assert arg is not None
    return arg.group(1).split()


def _adapter_mirrors() -> list[str]:
    text = ADAPTER.read_text(encoding="utf-8")
    block = text.split("_GIT_MIRRORS = (", 1)[1].split(")", 1)[0]
    return re.findall(r'"([^"]+)"', block)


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


class BuildNetworkContracts(unittest.TestCase):
    """D-26/D-27 (b36): expanded, build-probed, proxy-usable mirror chain."""

    def test_dockerfile_declares_expanded_mirror_pool(self):
        self.assertEqual(_dockerfile_mirrors(), EXPECTED_MIRRORS)

    def test_adapter_and_dockerfile_share_the_mirror_pool(self):
        self.assertEqual(_adapter_mirrors(), _dockerfile_mirrors())

    def test_dockerfile_probes_every_source_at_build_time(self):
        dockerfile = DOCKERFILE.read_text(encoding="utf-8")
        self.assertIn("gh-mirror-probe", dockerfile)
        self.assertIn("/opt/aisc/gh-mirrors.healthy", dockerfile)
        self.assertIn("/opt/aisc/gh-mirrors.proxy", dockerfile)
        # The probe iterates the configured candidates (not a hard-coded pair).
        self.assertIn('for m in $candidates; do', dockerfile)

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
                f'printf \'%s\\n\' "$*" >> "{requests}"\n'
                "exit 0\n",
                encoding="utf-8",
            )
            stub.chmod(0o755)
            script = script.replace("/opt/aisc", str(root / "opt"))
            env = {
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
            stub.chmod(0o755)
            script = script.replace("/opt/aisc", str(root / "opt"))
            env = {
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                "GH_PROXY": "https://ok.example/ https://dead.example/",
                "USE_CN_MIRROR": "0",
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
            stub.chmod(0o755)
            script = script.replace("/opt/aisc", str(root / "opt"))
            env = {
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                "GH_PROXY": "",
                "USE_CN_MIRROR": "0",
                "MIHOMO_VERSION": "v1.19.33",
            }
            subprocess.run(["sh", "-c", script], check=True, env=env,
                           capture_output=True, text=True)
            state = (root / "opt" / "gh-mirrors.proxy").read_text().strip()
            healthy = (root / "opt" / "gh-mirrors.healthy").read_text().split()
            self.assertEqual(state, "0")
            self.assertEqual(healthy, [])

    def test_staging_scripts_have_mirror_and_direct_candidates(self):
        cc_switch = (ROOT / "scripts" / "stage-cc-switch.sh").read_text(encoding="utf-8")
        self.assertIn('mirrors = ["https://ghfast.top/", "https://gh-proxy.com/"', cc_switch)
        self.assertIn('""]', cc_switch)
        self.assertIn("https://gh-proxy.top/", cc_switch)

        npm = (ROOT / "scripts" / "stage-npm.sh").read_text(encoding="utf-8")
        self.assertIn('for m in "https://ghfast.top/" "https://gh-proxy.com/"', npm)
        self.assertIn('""', npm)
        self.assertIn("https://gh-proxy.top/", npm)

        mihomo = (ROOT / "tools" / "stage-mihomo.sh").read_text(encoding="utf-8")
        self.assertIn('MIRRORS=("https://ghfast.top/" "https://gh-proxy.com/"', mihomo)
        self.assertIn('for mirror in "${MIRRORS[@]}" ""', mihomo)
        self.assertIn("https://gh-proxy.top/", mihomo)

    def test_cc_switch_api_resolver_has_tested_mirror_fallback(self):
        resolver = (ROOT / "src" / "aisc" / "application" / "cc_switch_resolver.py").read_text(encoding="utf-8")
        self.assertIn('DEFAULT_API_MIRROR_PREFIX = "https://gh-proxy.com/"', resolver)
        self.assertIn("if self._api_base == DEFAULT_API_BASE:", resolver)


if __name__ == "__main__":
    unittest.main()
