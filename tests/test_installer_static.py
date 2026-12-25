"""docker-resource-lifecycle C3: installer static contracts.

The installers must route every Docker mutation through the centralized
maintenance service — no reimplemented filter rules, no direct docker
rm/rmi chains (02 §2/§5). These tests pin the structural facts the plan
freezes so a regression reads as a red test, not as a shipped installer.
"""

from __future__ import annotations

import unittest
import os
import subprocess
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
NSIS = REPO / "workbench" / "src-tauri" / "nsis" / "installer.nsi"
INNO = REPO / "packaging" / "windows" / "installer.iss"
INSTALL_PS1 = REPO / "packaging" / "install.ps1"
INSTALL_SH = REPO / "packaging" / "install.sh"
UNINSTALL_PS1 = REPO / "packaging" / "uninstall.ps1"
UNINSTALL_SH = REPO / "packaging" / "uninstall.sh"


def _lines(path: Path) -> list:
    return path.read_text(encoding="utf-8").splitlines()


class NsisStaticTests(unittest.TestCase):
    """C1: the Tauri NSIS main installer path."""

    def setUp(self):
        self.lines = _lines(NSIS)
        self.text = "\n".join(self.lines)

    @unittest.skipUnless(os.name == "nt", "Windows NSIS")
    def test_silent_uninstall_returns_50_to_original_caller(self):
        compiler = Path(os.environ["LOCALAPPDATA"]) / "tauri/NSIS/makensis.exe"
        if not compiler.exists():
            self.skipTest("Tauri NSIS unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            launcher = Path(tmp) / "uninstall.exe"
            subprocess.run([str(compiler), "/V2", "/INPUTCHARSET", "UTF8", f"/DAISC_LAUNCHER={launcher}",
                            str(NSIS)], check=True)
            # No installed application or worker in this disposable directory.
            for switch in ("/S", "/P", "/UPDATE"):
                result = subprocess.run([str(launcher), switch], timeout=10)
                self.assertEqual(result.returncode, 50, switch)

    def test_installed_state_blocks_overwrite_before_any_install_page_writes(self):
        installer = self.text.rsplit("Function .onInit", 1)[1]
        self.assertLess(installer.index("Call DetectInstallation"),
                        installer.index("!insertmacro MUI_LANGDLL_DISPLAY"))
        checks = installer.split("Section EarlyChecks", 1)[1]
        self.assertLess(checks.index("Call DetectInstallation"), checks.index("InitPluginsDir"))
        self.assertIn("SetErrorLevel 49", self.text)
        self.assertIn("CreateMutexW", checks.split("InitPluginsDir", 1)[0])
        self.assertIn("RegOpenKeyExW", self.text)
        self.assertNotIn("$(dontUninstall)", self.text)
        self.assertNotIn("$(reinstall)", self.text)
        self.assertEqual(self.text.count("${NSD_CreateRadioButton}"), 1)
        self.assertIn("${NSD_Check} $UninstallChoice", self.text)
        self.assertIn("MB_YESNO|MB_DEFBUTTON2", self.text)
        for value in ("InstallLocation", "DisplayVersion", "UninstallString", "InstalledVersion"):
            self.assertRegex(self.text, rf'ReadRegStr .* "{value}"')

    def test_confirmed_uninstall_waits_for_interactive_worker_then_quits(self):
        leave = self.text.split("Function LeaveInstalled\n")[1].split("FunctionEnd")[0]
        self.assertLess(leave.index("IDYES confirmed"), leave.index("Call DetectInstallation"))
        self.assertIn("Call UninstallDetected", leave)
        self.assertTrue(leave.rstrip().endswith("Quit"))
        dispatch = self.text.split("Function UninstallDetected\n")[1].split("FunctionEnd")[0]
        self.assertIn('StrCmp $DetectedVersion "2.1.19"', dispatch)
        self.assertIn('StrCmp $DetectedVersion "2.2.2"', dispatch)
        self.assertIn("$(MANUAL_UNINSTALL)", dispatch)
        self.assertIn('InteractiveUninstaller', dispatch)
        # NSIS without a trailing _?= detaches and loses the worker's exit code.
        self.assertRegex(dispatch, r"""ExecWait '"\$PLUGINSDIR\\[^"]+\.exe" /KEEPDOCKER _\?=\$DetectedDir' \$\d""")
        self.assertNotIn(" /S ", dispatch)

    def test_confirmed_uninstall_requires_clean_files_and_registration_before_success(self):
        dispatch = self.text.split("Function UninstallDetected\n")[1].split("FunctionEnd")[0]
        checks = dispatch.rsplit("ExecWait", 1)[1].split("$(REMOVAL_VERIFIED)")[0]
        self.assertIn("IfErrors failed", checks)
        self.assertIn("StrCmp $0 0 0 failed", checks)
        for name in ("${MAINBINARYNAME}.exe", "aisc.exe", "uninstall.exe", "uninstall-ui.exe"):
            self.assertIn("$DetectedDir\\" + name, checks)
        self.assertIn("RegOpenKeyExW", checks)
        self.assertIn("${UNINSTKEY}", checks)
        self.assertIn("$(REMOVAL_VERIFIED)", dispatch)
        self.assertIn("$(REMOVAL_INCOMPLETE)", dispatch)

    def test_confirmed_uninstall_rejects_redirected_paths_and_wrong_worker(self):
        dispatch = self.text.split("Function UninstallDetected\n")[1].split("FunctionEnd")[0]
        before_copy, after_copy = dispatch.split("CopyFileW", 1)
        self.assertIn("CreateMutexW", self.text.split("Function LeaveInstalled")[1].split("FunctionEnd")[0])
        self.assertIn("GetDriveTypeW", before_copy)
        self.assertIn("aisc.exe", before_copy)
        self.assertIn("${MAINBINARYNAME}.exe", before_copy)
        self.assertIn("GetParent", before_copy)
        self.assertIn("0x400", before_copy)  # FILE_ATTRIBUTE_REPARSE_POINT
        self.assertIn("0x410", before_copy)  # also reject directories
        before_exec = after_copy.split("ExecWait", 1)[0]
        self.assertIn("ProductName", before_exec)
        self.assertIn("FileVersion", before_exec)
        self.assertIn("$DetectedVersion", before_exec)
        self.assertIn("${PRODUCTNAME}", before_exec)

    def test_preflight_runs_before_webview_or_install_and_aborts_on_conflict(self):
        checks = self.text.split("Section EarlyChecks", 1)[1].split("SectionEnd", 1)[0]
        self.assertIn('maintenance upgrade-preflight --install-dir "$INSTDIR"', checks)
        self.assertIn('SetErrorLevel 42', checks)
        self.assertIn('Abort', checks.split('SetErrorLevel 42', 1)[1])
        self.assertLess(self.text.index("Section EarlyChecks"), self.text.index("Section Install"))
        install = self.text.split("Section Install\n", 1)[1].split("SectionEnd", 1)[0]
        self.assertNotIn(r'Delete "$INSTDIR\aisc-bundle\container\downloads', install)

    def test_transaction_owns_registration_and_exit_codes(self):
        install = self.text.split("Section Install\n", 1)[1].split("SectionEnd", 1)[0]
        staging, registration = install.split("maintenance upgrade-install", 1)
        self.assertIn(r'SetOutPath "$PLUGINSDIR\s"', staging)
        self.assertIn(r'WriteUninstaller "$PLUGINSDIR\s\uninstall-ui.exe"', staging)
        self.assertIn('File "/oname=uninstall.exe"', staging)
        worker = self.text.split("Function un.onInit", 1)[1].split("FunctionEnd", 1)[0]
        self.assertIn("SetErrorLevel 50", worker)
        self.assertNotIn("un.SkipIfPassive", self.text)
        self.assertNotIn("WriteReg", staging)
        self.assertIn('--register "${VERSION}" $PathAction ${ESTIMATEDSIZE}', registration)
        self.assertNotIn('WriteRegStr SHCTX "${UNINSTKEY}"', registration)
        self.assertLess(registration.index("Abort"), registration.index("CreateOrUpdateStartMenuShortcut"))
        from aisc.application import upgrade_install
        for number, name in enumerate(("STAGE_FAILED", "REPLACEMENT_FAILED",
                                       "VERIFICATION_FAILED", "ROLLBACK_BLOCKED"), 43):
            self.assertEqual(getattr(upgrade_install, name), number)
            self.assertIn(f"!define {name} {number}", self.text)
            self.assertIn("${" + name + "}", registration)
        self.assertEqual(upgrade_install.CLEANUP_PENDING, 48)
        self.assertIn("!define CLEANUP_PENDING 48", self.text)
        warning = registration.split("$0 == ${CLEANUP_PENDING}", 1)[1].split("${EndIf}", 1)[0]
        self.assertIn("DetailPrint", warning)
        self.assertIn("MessageBox", warning)

    def test_resource_directories_survive_handlebars_rendering(self):
        # A single backslash escapes the placeholder in Tauri's renderer.
        self.assertNotRegex(self.text, r"(?<!\\)\\\{\{")
        self.assertIn(r'CreateDirectory "$PLUGINSDIR\s\\{{this}}"', self.text)

    def test_uninstaller_has_no_install_stage_or_cross_section_jumps(self):
        uninstall = self.text.split("Section Uninstall\n", 1)[1].split("SectionEnd", 1)[0]
        self.assertNotIn("stage_failed", uninstall)
        self.assertNotIn(r"$PLUGINSDIR\s", uninstall)

    def test_routes_cleanup_through_the_maintenance_service(self):
        self.assertNotIn("maintenance docker-cleanup --context uninstall", self.text)
        self.assertIn('maintenance uninstall-data $0', self.text)
        self.assertNotIn("docker rm -f", self.text)
        self.assertNotIn("docker rmi -f", self.text)
        self.assertIn("maintenance docker-cleanup --context upgrade", self.text)
        self.assertIn("maintenance docker-rebuild", self.text)
        self.assertIn("maintenance docker-scan --context upgrade --format text", self.text)

    def test_no_direct_docker_mutation_commands(self):
        """The KI-4 duplicate discovery/ps/rm/rmi chain is gone. Manual
        commands inside user-facing LangStrings are fine (they quote the
        docker CLI for the USER to run); executable lines are not."""
        forbidden = ("docker ps -aq", "docker rm -f", "docker rmi -f",
                     "'where docker'", "un.FindDockerCli")
        for i, line in enumerate(self.lines, 1):
            if line.strip().startswith("LangString"):
                continue  # user-facing manual instructions
            for pat in forbidden:
                self.assertNotIn(
                    pat, line, f"line {i} reintroduces direct docker mutation: {pat}"
                )

    def test_cleanup_runs_before_any_file_deletion(self):
        """The sidecar performs the cleanup — it must still exist when the
        call runs (02 §3/C1: cleanup moved ahead of the File deletes)."""
        un_start = self.text.index("Section Uninstall")
        cleanup = self.text.index("maintenance uninstall-data")
        first_delete = self.text.index('Delete "$INSTDIR\\${MAINBINARYNAME}.exe"')
        self.assertTrue(un_start < cleanup < first_delete)

    def test_keepdocker_and_update_gates(self):
        self.assertIn("/KEEPDOCKER", self.text)
        self.assertIn("$KeepDockerMode <> 1", self.text)
        # /UPDATE never runs the uninstall-style image deletion.
        cleanup_block = self.text[self.text.index("${If} $DeleteDockerCheckboxState = 1"):self.text.index("maintenance uninstall-data")]
        self.assertIn("${AndIf} $UpdateMode <> 1", cleanup_block)
        self.assertIn("${AndIf} $KeepDockerMode <> 1", cleanup_block)
        self.assertIn('StrCpy $0 "$0 --docker"', cleanup_block)

    def test_selected_data_requires_sidecar_confirmation_before_removals(self):
        section = self.text.split("Section Uninstall\n", 1)[1].split("SectionEnd", 1)[0]
        before, after = section.split("maintenance uninstall-data", 1)
        self.assertIn("--personal", before)
        self.assertIn("--toolchains", before)
        self.assertIn("Abort", after.split("Delete ", 1)[0])
        self.assertNotIn("Delete ", before)
        self.assertNotIn("rmdir /r ", section.lower())
        self.assertIn('DeleteRegValue SHCTX "${MANUPRODUCTKEY}" "InstalledVersion"', after)
        self.assertIn("Call un.RemoveInstDirFromPath", after)
        self.assertIn("GetFileAttributesW", self.text.split("Function un.onInit", 1)[1])

    def test_upgrade_capture_precedes_file_overwrite(self):
        capture = self.text.index("Call CaptureOldImageId")
        first_file = self.text.index('File "${MAINBINARYSRCPATH}')
        self.assertLess(capture, first_file)

    def test_upgrade_rebuild_after_install(self):
        rebuild = self.text.index("Call UpgradeDockerLifecycle")
        post_hook = self.text.index("NSIS_HOOK_POSTINSTALL")
        self.assertGreater(rebuild, post_hook)

    def test_manual_reinstall_counts_as_upgrade(self):
        """2026-08-26 smoke finding: the maintenance page's reinstall path
        never sets /UPDATE — the lifecycle must also fire when a previous
        install existed (fresh installs still skip)."""
        self.assertIn("$HadPreviousInstall", self.text)

    def test_sidecar_referenced_by_pattern_not_hardcoded_name(self):
        # aisc*.exe matches the observed plain aisc.exe install name AND
        # any arch-suffixed variant (2026-08-26 smoke finding).
        self.assertIn('FindFirst $0 $1 "$INSTDIR\\aisc*.exe"', self.text)
        self.assertNotIn("aisc-x86_64-pc-windows-msvc", self.text)

    def test_scan_parser_compares_real_control_chars(self):
        """2026-08-26 R2 smoke: "\\r"/"\\n" are literal backslash+letter in
        NSIS and never match a real line break — the whole scan collapsed
        into one unparsed line and the old-image id came back empty. The
        real chars are $-prefixed ($\r / $\n)."""
        body = self.text[self.text.index("Function ExtractDefaultImageId"):]
        body = body[: body.index("FunctionEnd")]
        self.assertIn('== "$\\r"', body)
        self.assertIn('== "$\\n"', body)
        self.assertNotIn('== "\\r"', body)
        self.assertNotIn('== "\\n"', body)

    def test_upgrade_handoff_records_failure_even_for_silent_installs(self):
        body = self.text.split("Function UpgradeDockerLifecycle", 1)[1].split("FunctionEnd", 1)[0]
        pending = body.index('"DockerHint" "rebuild_pending"')
        self.assertLess(body.index("$HadPreviousInstall"), pending)
        self.assertLess(pending, body.index("Call FindAiscCli"))
        self.assertNotIn("Silent", body)
        self.assertIn('maintenance docker-rebuild', body)
        self.assertIn('--guarded --expected-image-id "$OldImageId"', body)
        self.assertLess(body.index("maintenance docker-rebuild"), body.index('"DockerHint" "rebuild_complete"'))
        self.assertNotIn("--old-image-id", body)

    def test_all_uninstall_cleanup_is_opt_in(self):
        show = self.text.split("Function un.ConfirmShow", 1)[1].split("FunctionEnd", 1)[0]
        self.assertNotIn("${NSD_Check}", show)
        for control in ("DeleteAppDataCheckbox", "DeleteDockerCheckbox", "ToolchainCheckbox"):
            self.assertIn("${NSD_Uncheck} $" + control, show)

    def test_uninstall_preserves_unowned_path_text(self):
        read = self.text.split("Function ${UN}PathRead", 1)[1].split("FunctionEnd", 1)[0]
        self.assertIn("IfErrors", read.split("ReadRegStr $PathRaw", 1)[1])
        remove = self.text.split("Function ${UN}RemovePathEntryExact", 1)[1].split("FunctionEnd", 1)[0]
        self.assertNotIn("ExcludePathEntry", remove)
        self.assertIn("StrCmpS", remove)

    def test_path_handles_are_pointer_sized(self):
        """2026-08-26 R4 smoke (critical): `i` System::Call slots truncate
        the 64-bit HKEY on x64 NSIS - RegQueryValueExW then always failed
        and every PATH rewrite wrote the empty fallback, wiping the user's
        entire PATH as an empty REG_SZ. Handles must ride pointer-sized
        (p) slots."""
        body = self.text[self.text.index("Function ${UN}PathRead"):]
        body = body[: body.index("FunctionEnd")]
        self.assertIn("*p .r1", body)
        self.assertIn("p 0x80000001", body)
        self.assertIn("(p r1,", body)
        self.assertNotIn("(i r1", body)
        self.assertNotIn("*i .r1", body)

    def test_silent_move_probes_without_the_previous_owned_cli(self):
        probe = self.text.split("Function ${UN}AddInstDirToPath", 1)[1].split("FunctionEnd", 1)[0]
        self.assertIn('"PathEntryOwned"', probe)
        self.assertIn('"PathEntry"', probe)
        self.assertLess(probe.index("Call ${UN}ExcludePathEntry"), probe.index("Call WhereAiscProbe"))
        self.assertNotIn("PathWrite", probe)
        exclude = self.text.split("Function ${UN}ExcludePathEntry", 1)[1].split("FunctionEnd", 1)[0]
        self.assertNotIn("PathWrite", exclude)

    def test_path_never_written_after_failed_read(self):
        """Defense in depth: both PATH mutation paths (add + remove) bail
        when the registry read failed - an empty $PathRaw must never reach
        PathWrite."""
        self.assertIn("Var PathOk", self.text)
        self.assertGreaterEqual(self.text.count("${If} $PathOk <> 1"), 2)

    def test_no_docker_format_flag_in_nsis(self):
        """KI-5 lesson: literal docker CLI calls in this template can never
        use --format (double braces are handlebars). All docker argv now
        ride the sidecar, so no nsExec line may carry a docker CLI call at
        all — the maintenance commands are the only Docker surface."""
        for i, line in enumerate(self.lines, 1):
            if "nsExec::" not in line:
                continue
            self.assertNotIn(
                '" docker', line,
                f"line {i} shells out to docker directly instead of the sidecar",
            )


class InnoStaticTests(unittest.TestCase):
    """C2: the secondary Inno installer rides the same service."""

    def setUp(self):
        if not INNO.exists():
            self.skipTest("installer.iss not present")
        self.text = INNO.read_text(encoding="utf-8")

    def test_routes_through_the_maintenance_service(self):
        self.assertIn("maintenance docker-scan", self.text)
        self.assertIn("maintenance docker-cleanup", self.text)
        self.assertIn("maintenance docker-rebuild", self.text)

    def test_staged_helper_not_the_old_exe(self):
        """02 §C2.1: the NEW helper is extracted from THIS installer —
        the old aisc.exe may predate the maintenance commands."""
        self.assertIn("ExtractTemporaryFile('aisc-new.exe')", self.text)
        self.assertIn("dontcopy", self.text)

    def test_uninstall_cleanup_before_file_removal(self):
        """usUninstall fires before file deletion (usPostUninstall is too
        late) — the CALL inside the handler must sit between them."""
        handler = self.text.index("CurUninstallStepChanged")
        us = self.text.index("= usUninstall then", handler)
        cleanup = self.text.index("UninstallDockerCleanup", handler)
        post = self.text.index("= usPostUninstall then", handler)
        self.assertTrue(us < cleanup < post)


class PortableScriptStaticTests(unittest.TestCase):
    """D: portable install/uninstall scripts never reimplement filters."""

    def test_uninstall_ps1_routes_through_maintenance(self):
        if not UNINSTALL_PS1.exists():
            self.skipTest("portable scripts not present")
        text = UNINSTALL_PS1.read_text(encoding="utf-8")
        self.assertIn("maintenance docker-cleanup", text)
        self.assertNotIn("docker ps -aq --filter", text)
        self.assertNotIn("docker rmi -f", text)

    def test_uninstall_sh_routes_through_maintenance(self):
        if not UNINSTALL_SH.exists():
            self.skipTest("portable scripts not present")
        text = UNINSTALL_SH.read_text(encoding="utf-8")
        self.assertIn("maintenance docker-cleanup", text)
        self.assertNotIn("docker ps -aq --filter", text)
        self.assertNotIn("docker rmi -f", text)

    def test_keep_docker_flag_exists(self):
        """PowerShell switch is unhyphenated, POSIX uses hyphens — either
        spelling satisfies the keep option contract (01 §6)."""
        for path in (UNINSTALL_PS1, UNINSTALL_SH):
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8").lower().replace("-", "")
            self.assertIn("keepdockerresources", text,
                          f"{path.name} must honor the keep option")


if __name__ == "__main__":
    unittest.main()
