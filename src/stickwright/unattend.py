"""Build the autounattend.xml that carries the Windows setup options."""

from __future__ import annotations

import re
from dataclasses import dataclass
from xml.sax.saxutils import escape

_RESERVED = {
    "administrator", "guest", "defaultaccount", "wdagutilityaccount", "system",
    "network service", "local service", "none", "con", "prn", "aux", "nul",
}  # fmt: skip


@dataclass
class WindowsOptions:
    bypass_requirements: bool = False
    allow_offline_account: bool = False
    local_user: str = ""
    skip_privacy: bool = False
    no_bitlocker: bool = False

    def __bool__(self) -> bool:
        return any(vars(self).values())


def username_problem(name: str) -> str | None:
    """Say why a local account name is unusable, or None if it is fine."""
    if not name:
        return None
    if len(name) > 20:
        return "Windows account names can have at most 20 characters."
    if not re.fullmatch(r"\w[\w .-]*", name) or name[-1] in " .":
        return "Use letters, digits, spaces, dots, dashes and underscores only."
    if name.lower() in _RESERVED or re.fullmatch(r"(com|lpt)\d", name.lower()):
        return f'"{name}" is reserved by Windows.'
    return None


def build(opts: WindowsOptions, arch: str = "amd64") -> str:
    problem = username_problem(opts.local_user)
    if problem:
        raise ValueError(problem)
    if arch not in ("amd64", "arm64", "x86"):
        raise ValueError(f"unknown architecture {arch}")

    def component(name: str, body: str) -> str:
        return (
            f'    <component name="{name}" processorArchitecture="{arch}" '
            'language="neutral" publicKeyToken="31bf3856ad364e35" versionScope="nonSxS">\n'
            f"{body}    </component>\n"
        )

    def commands(lines: list[str]) -> str:
        out = "      <RunSynchronous>\n"
        for i, line in enumerate(lines, 1):
            out += (
                '        <RunSynchronousCommand wcm:action="add">\n'
                f"          <Order>{i}</Order>\n"
                f"          <Path>{escape(line)}</Path>\n"
                "        </RunSynchronousCommand>\n"
            )
        return out + "      </RunSynchronous>\n"

    passes = ""
    if opts.bypass_requirements:
        body = "      <UserData><ProductKey><Key/></ProductKey></UserData>\n" + commands(
            [
                f"reg add HKLM\\SYSTEM\\Setup\\LabConfig /v Bypass{what}Check /t REG_DWORD /d 1 /f"
                for what in ("TPM", "SecureBoot", "RAM", "CPU", "Storage")
            ]
        )
        passes += '  <settings pass="windowsPE">\n'
        passes += component("Microsoft-Windows-Setup", body) + "  </settings>\n"

    if opts.allow_offline_account:
        body = commands(
            [
                "reg add HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\OOBE "
                "/v BypassNRO /t REG_DWORD /d 1 /f"
            ]
        )
        passes += '  <settings pass="specialize">\n'
        passes += component("Microsoft-Windows-Deployment", body) + "  </settings>\n"

    oobe = ""
    if opts.skip_privacy or opts.local_user:
        shell = ""
        if opts.skip_privacy:
            shell += "      <OOBE><ProtectYourPC>3</ProtectYourPC></OOBE>\n"
        if opts.local_user:
            user = escape(opts.local_user)
            shell += (
                "      <UserAccounts><LocalAccounts>\n"
                '        <LocalAccount wcm:action="add">\n'
                f"          <Name>{user}</Name>\n"
                f"          <DisplayName>{user}</DisplayName>\n"
                "          <Group>Administrators</Group>\n"
                "          <Password><Value></Value><PlainText>true</PlainText></Password>\n"
                "        </LocalAccount>\n"
                "      </LocalAccounts></UserAccounts>\n"
                "      <FirstLogonCommands>\n"
                '        <SynchronousCommand wcm:action="add">\n'
                "          <Order>1</Order>\n"
                f'          <CommandLine>net user "{user}" /logonpasswordchg:yes</CommandLine>\n'
                "        </SynchronousCommand>\n"
                "      </FirstLogonCommands>\n"
            )
        oobe += component("Microsoft-Windows-Shell-Setup", shell)
    if opts.no_bitlocker:
        oobe += component(
            "Microsoft-Windows-SecureStartup-FilterDriver",
            "      <PreventDeviceEncryption>true</PreventDeviceEncryption>\n",
        )
    if oobe:
        passes += f'  <settings pass="oobeSystem">\n{oobe}  </settings>\n'

    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<unattend xmlns="urn:schemas-microsoft-com:unattend" '
        'xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State">\n'
        f"{passes}</unattend>\n"
    )
