# SPDX-License-Identifier: LGPL-3.0-only
"""One API key per provider id in the system keyring (S8, odd/tasks/agent-config.md), without Qt or a dependency.

Linux: the Secret Service through ``secret-tool``; macOS: the login Keychain through ``security``; Windows: the
Credential Manager through ctypes. The key goes to a program only through its stdin. An entry holds ``<origin> <key>``,
the origin being the scheme, host and port of the provider's address: a key is given only for the origin it was saved
for, and one entry per id means a save replaces it and a delete removes it whatever its origin.

Where the keyring cannot be used the key stays in this process's memory, never in a file, a preference or
``os.environ``. No exception raised here holds a key, not even in its ``__context__``: a caught exception's text is
taken and the new one raised after its ``except`` block, since ``TimeoutExpired`` holds the program's output.

The calls are synchronous and NOT for the GUI thread: the keyring may ask the user to unlock it, and each program run
(up to five in a call) waits for that up to ``TIMEOUT`` seconds before it is killed.
"""

import ctypes
import os
import re
import shutil
# Audited: only runs secret-tool or security, found on PATH, with an argument list and no shell; ids are checked and the
# key goes through stdin (added nosec B404)
import subprocess  # nosec B404
import sys
import urllib.parse

from ..i18n import translate

KEYRING, SESSION = "keyring", "session"  # where a key is kept (KeyStore.where)
TIMEOUT = 120  # seconds for one run of the keyring's program, an unlock prompt included
DETAIL_LENGTH = 200  # characters of a program's error shown to the user
# What a keyring program needs: its folders, the locale and the session D-Bus. Not FreeCAD's LD_LIBRARY_PATH or
# PYTHONHOME (an AppImage's), nor any key the user has in the environment.
ENVIRONMENT = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LANGUAGE", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
SECURITY_LINE = 4095  # bytes `security -i` reads as one command, the new line included; it runs the rest as another
CRED_TYPE_GENERIC, CRED_PERSIST_LOCAL_MACHINE = 1, 2
CRED_MAX_BLOB = 2560  # bytes
ERROR_NOT_FOUND = 1168

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9:._-]{0,127}")  # no option, no quote, no other entry's name
_HOST = re.compile(r"[a-z0-9._-]+|[0-9a-f:.]+")  # a name or IPv4 address, or an IPv6 one
_KEY = re.compile(r"[ -~]+")  # printable ASCII: an HTTP header must carry it
_SESSION_KEYS = {}  # {provider id: _SessionKey}, the keys no keyring took, for every KeyStore of this process


class KeyStoreError(Exception):
    """A key was refused or the keyring failed; the message is for the user and never holds a key."""


class _SessionKey:
    """A key in memory: a class, so that no repr shows it."""

    def __init__(self, origin, key):
        self.origin, self.key = origin, key


def _checked_id(provider_id):
    if not _ID.fullmatch(provider_id):
        raise ValueError("invalid provider id")  # a caller's error, and the text could be a key: not shown
    return provider_id


def _checked_key(key):
    key = key.strip()
    if not key:
        raise KeyStoreError(translate("MaxFCAgent", "The API key is empty."))
    if not _KEY.fullmatch(key):
        raise KeyStoreError(translate("MaxFCAgent", "The API key was not saved: it has a line break, a control "
                                                    "character or a character that is not ASCII. Copy it again from "
                                                    "your provider."))
    return key


def url_origin(url):
    """``scheme://host:port`` of ``url``, in lower case and always with the port."""
    try:
        parts = urllib.parse.urlsplit(url)
        scheme, host, port = parts.scheme, parts.hostname or "", parts.port
        if "\\" in parts.netloc:  # a browser takes it for a slash, and so another server than urlsplit
            host = ""
    except ValueError:
        scheme = host = ""
    if scheme not in ("http", "https") or not _HOST.fullmatch(host):
        raise KeyStoreError(translate("MaxFCAgent", "The provider's address must be http:// or https:// followed by "
                                                    "a server name."))
    if port is None:
        port = 443 if scheme == "https" else 80
    return "%s://%s:%d" % (scheme, "[%s]" % host if ":" in host else host, port)


def _too_long():
    return KeyStoreError(translate("MaxFCAgent", "the key is too long for it"))


def _escaped(text):
    """``text`` as it goes between the double quotes of a `security -i` command."""
    return text.replace("\\", "\\\\").replace('"', '\\"')


class _ProgramKeyring:
    """A keyring reached through the program ``name``."""

    def __init__(self, which, run, environ):
        self._which, self._run_program = which, run
        self._env = {name: value for name, value in environ.items()
                     if name in ENVIRONMENT or name.startswith("LC_")}

    def _missing(self):
        return translate("MaxFCAgent", "%s was not found") % self.name

    def _run(self, args, data="", key=None):
        """Run the program with ``data`` on its stdin: ``(exit code, stdout, stderr)``, the stderr fit for the user,
        without ``key``."""
        program = self._which(self.name)
        if program is None:
            raise KeyStoreError(self._missing())
        try:
            result = self._run_program([program, *args], input=data.encode("ascii"), capture_output=True,
                                       timeout=TIMEOUT, env=self._env)
        except subprocess.TimeoutExpired:
            detail = translate("MaxFCAgent", "timed out after %d seconds") % TIMEOUT
        except OSError as exc:
            detail = exc.strerror or type(exc).__name__
        else:
            error = result.stderr.decode("utf-8", "replace")
            if key:  # before the cut, which could leave a part of it
                error = error.replace(key, "***").replace(_escaped(key), "***")
            error = " ".join(error.split())
            if len(error) > DETAIL_LENGTH:
                error = error[:DETAIL_LENGTH] + "…"
            return result.returncode, result.stdout.decode("utf-8", "replace"), error
        raise KeyStoreError(detail)

    @staticmethod
    def _failure(code, error):
        return KeyStoreError(error or translate("MaxFCAgent", "exit code %d") % code)


class _SecretTool(_ProgramKeyring):
    """Linux. ``secret-tool`` exits 1 both without an entry and on an error, and prints only the error."""

    name = "secret-tool"

    def _missing(self):
        return translate("MaxFCAgent", "secret-tool was not found; install it: the package is libsecret-tools on "
                                       "Debian and Ubuntu, usually libsecret elsewhere")

    @staticmethod
    def _attributes(provider_id):
        return ["application", "maxfcagent", "provider", provider_id]

    def write(self, provider_id, origin, key):
        entry = "%s %s" % (origin, key)
        code, _, error = self._run(["store", "--label=MaxFCAgent API key", *self._attributes(provider_id)], entry,
                                   key=key)
        if code:
            raise self._failure(code, error)

    def find(self, provider_id):
        code, entry, error = self._run(["lookup", *self._attributes(provider_id)])
        if not code:
            return entry
        if not error:  # no entry, or one still locked since the user closed the prompt: only search tells
            code, listed, error = self._run(["search", *self._attributes(provider_id)])
            if not code and not listed:
                return None
            if not code:
                raise KeyStoreError(translate("MaxFCAgent", "it is locked"))
        raise self._failure(code, error)

    def clear(self, provider_id):
        code, _, error = self._run(["clear", *self._attributes(provider_id)])
        if code and error:
            raise self._failure(code, error)


class _Security(_ProgramKeyring):
    """macOS. ``security -i`` takes the command that holds the key from its stdin; the others hold none."""

    name = "security"
    NOT_FOUND = 44

    def write(self, provider_id, origin, key):
        command = 'add-generic-password -U -s "MaxFCAgent" -a "%s" -w "%s"\n' % (
            provider_id, _escaped("%s %s" % (origin, key)))
        if len(command) > SECURITY_LINE:
            raise _too_long()
        code, _, error = self._run(["-i"], command, key=key)
        if code:
            raise self._failure(code, error)

    def _entry(self, action, provider_id, *options):
        """The stdout of ``action`` on the entry, or None when there is none."""
        code, out, error = self._run([action, "-s", "MaxFCAgent", "-a", provider_id, *options])
        if code == self.NOT_FOUND:
            return None
        if code:
            raise self._failure(code, error)
        return out

    def find(self, provider_id):
        entry = self._entry("find-generic-password", provider_id, "-w")
        return None if entry is None else entry.removesuffix("\n")

    def clear(self, provider_id):
        self._entry("delete-generic-password", provider_id)


class _FILETIME(ctypes.Structure):
    _fields_ = [("Low", ctypes.c_uint32), ("High", ctypes.c_uint32)]


class CREDENTIALW(ctypes.Structure):
    """wincred.h's, with c_uint32 for DWORD, so that it has the same layout on every system (the tests)."""

    _fields_ = [("Flags", ctypes.c_uint32), ("Type", ctypes.c_uint32), ("TargetName", ctypes.c_wchar_p),
                ("Comment", ctypes.c_wchar_p), ("LastWritten", _FILETIME), ("CredentialBlobSize", ctypes.c_uint32),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", ctypes.c_uint32),
                ("AttributeCount", ctypes.c_uint32), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", ctypes.c_wchar_p), ("UserName", ctypes.c_wchar_p)]


class _CredentialManager:
    """Windows: a generic credential ``MaxFCAgent/<provider id>`` of this user on this machine."""

    def __init__(self, advapi32, last_error):
        self._dll = ctypes.WinDLL("advapi32", use_last_error=True) if advapi32 is None else advapi32
        self._last_error = ctypes.get_last_error if last_error is None else last_error
        pointer, dword, text = ctypes.POINTER(CREDENTIALW), ctypes.c_uint32, ctypes.c_wchar_p
        for name, argtypes, restype in (("CredWriteW", [pointer, dword], ctypes.c_int),
                                        ("CredReadW", [text, dword, dword, ctypes.POINTER(pointer)], ctypes.c_int),
                                        ("CredDeleteW", [text, dword, dword], ctypes.c_int),
                                        ("CredFree", [ctypes.c_void_p], None)):
            function = getattr(self._dll, name)
            function.argtypes, function.restype = argtypes, restype

    def _check(self, done):
        """Whether the call that returned ``done`` found the entry; raises on any other error."""
        if done:
            return True
        code = self._last_error()
        if code == ERROR_NOT_FOUND:
            return False
        raise KeyStoreError(translate("MaxFCAgent", "Windows error %d") % code)

    def write(self, provider_id, origin, key):
        blob = ("%s %s" % (origin, key)).encode("ascii")
        if len(blob) > CRED_MAX_BLOB:
            raise _too_long()
        credential = CREDENTIALW(
            Type=CRED_TYPE_GENERIC, TargetName="MaxFCAgent/" + provider_id, UserName=provider_id,
            CredentialBlobSize=len(blob), CredentialBlob=(ctypes.c_ubyte * len(blob)).from_buffer_copy(blob),
            Persist=CRED_PERSIST_LOCAL_MACHINE)
        self._check(self._dll.CredWriteW(ctypes.byref(credential), 0))

    def find(self, provider_id):
        found = ctypes.POINTER(CREDENTIALW)()
        if not self._check(self._dll.CredReadW("MaxFCAgent/" + provider_id, CRED_TYPE_GENERIC, 0,
                                               ctypes.byref(found))):
            return None
        try:
            return ctypes.string_at(found.contents.CredentialBlob, found.contents.CredentialBlobSize).decode(
                "utf-8", "replace")
        finally:
            self._dll.CredFree(found)

    def clear(self, provider_id):
        self._check(self._dll.CredDeleteW("MaxFCAgent/" + provider_id, CRED_TYPE_GENERIC, 0))


class KeyStore:
    """The API keys, by provider id (``api:<uuid>``; any other text than letters, digits and ``:._-`` is a
    ValueError). ``url`` is the provider's address, of which only the origin counts. Not for the GUI thread.

    ``platform``, ``which``, ``run`` and ``environ`` default to ``sys.platform``, ``shutil.which``, ``subprocess.run``
    and ``os.environ``; ``advapi32`` and ``last_error`` to Windows' DLL and ``ctypes.get_last_error``; ``memory`` to
    the one all the stores of this process share."""

    def __init__(self, *, platform=None, which=None, run=None, environ=None, advapi32=None, last_error=None,
                 memory=None):
        platform = sys.platform if platform is None else platform
        self._memory = _SESSION_KEYS if memory is None else memory
        if platform == "win32":
            self._keyring = _CredentialManager(advapi32, last_error)
        else:
            self._keyring = (_Security if platform == "darwin" else _SecretTool)(
                shutil.which if which is None else which, subprocess.run if run is None else run,
                os.environ if environ is None else environ)

    def save(self, provider_id, url, key):
        """Keep ``key`` in place of the provider's earlier one. Returns None when the keyring has it, or the text for
        the user that says it is only in memory and why; then an earlier key may still be in the keyring, unused
        while this one is in memory: until FreeCAD restarts or a delete that raises. Raises KeyStoreError, changing nothing, for a key or an address it refuses."""
        provider_id, origin, key = _checked_id(provider_id), url_origin(url), _checked_key(key)
        try:
            self._keyring.write(provider_id, origin, key)
            # The program's exit code is no proof: `security -i` may not give its command's, and secret-tool may not
            # tell an unlock prompt the user closed.
            if self._keyring.find(provider_id) == "%s %s" % (origin, key):
                self._memory.pop(provider_id, None)
                return None
            reason = translate("MaxFCAgent", "the saved key could not be read back")
        except KeyStoreError as exc:
            reason = str(exc)
        self._memory[provider_id] = _SessionKey(origin, key)
        return translate("MaxFCAgent", "The key could not be saved in the system keyring (%s). It is kept in memory "
                                       "only, until FreeCAD closes.") % reason

    def read(self, provider_id, url):
        """The provider's key, or None when there is none for the origin of ``url``. Raises KeyStoreError when the
        keyring fails or stays locked."""
        provider_id, origin = _checked_id(provider_id), url_origin(url)
        held = self._memory.get(provider_id)
        if held is not None:  # newer than what the keyring has
            return held.key if held.origin == origin else None
        try:
            entry = self._keyring.find(provider_id)
        except KeyStoreError as exc:
            reason = str(exc)
        else:
            saved_for, _, key = (entry or "").partition(" ")
            return key if saved_for == origin and _KEY.fullmatch(key) else None  # the entry may be changed outside
        raise KeyStoreError(translate("MaxFCAgent", "The system keyring could not be read (%s).") % reason)

    def where(self, provider_id, url):
        """Where the key ``read`` gives is kept: ``KEYRING``, ``SESSION`` (this process's memory) or None."""
        if self.read(provider_id, url) is None:
            return None
        return SESSION if provider_id in self._memory else KEYRING

    def delete(self, provider_id):
        """Forget the provider's key, in memory and in the keyring, whatever its origin; none is not an error. Raises
        KeyStoreError when the keyring may still have it."""
        provider_id = _checked_id(provider_id)
        self._memory.pop(provider_id, None)
        try:
            for _ in range(2):  # secret-tool leaves a locked entry without saying so; the look-up unlocks it
                self._keyring.clear(provider_id)
                if self._keyring.find(provider_id) is None:
                    return
            reason = translate("MaxFCAgent", "it is still there")
        except KeyStoreError as exc:
            reason = str(exc)
        raise KeyStoreError(translate("MaxFCAgent", "The key could not be removed from the system keyring (%s).")
                            % reason)
