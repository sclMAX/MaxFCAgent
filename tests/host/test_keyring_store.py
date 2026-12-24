# SPDX-License-Identifier: LGPL-3.0-only
"""S8 API keys in the system keyring (freecad/maxfcagent/chat/keyring_store.py): host python, no FreeCAD, no Qt.

Every program and the Windows DLL are fakes that keep their entries in a dict. No real one may run: ``subprocess`` is
blocked for the whole module, so a test that reached the user's keyring would fail."""

# Audited: subprocess is replaced by fakes, it runs nothing; the constants are an error message and invented environment
# values (added nosec B105 B108 B404)
import ctypes
import os
import subprocess  # nosec B404
import sys
import traceback
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent.chat import keyring_store  # noqa: E402
from freecad.maxfcagent.chat.keyring_store import KEYRING, SESSION, KeyStore, KeyStoreError  # noqa: E402

ID = "api:0b9f1c52-7d1e-4c5e-9a55-0d6a0c1f7a11"
OTHER_ID = "api:5e0c7d0e-2222-4c5e-9a55-0d6a0c1f7a11"
URL = "https://api.deepseek.com/v1"
KEY = 'sk-"quo\\ted" $HOME `x` \'1\''  # every character a shell or `security` could read as syntax
NEW_KEY = "sk-second-key"
SESSION_ONLY = "The key could not be saved in the system keyring (%s). It is kept in memory only, until FreeCAD closes."
NO_SECRET_TOOL = ("secret-tool was not found; install it: the package is libsecret-tools on Debian and "  # nosec B105
                  "Ubuntu, usually libsecret elsewhere")
NOT_READ_BACK = "the saved key could not be read back"
ENVIRON = {"PATH": "/usr/bin", "HOME": "/home/u", "LANG": "es_AR.UTF-8", "LC_ALL": "C.UTF-8",
           "XDG_RUNTIME_DIR": "/run/user/1000", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus"}
DROPPED = {"DEEPSEEK_API_KEY": KEY, "LD_LIBRARY_PATH": "/tmp/.mount/usr/lib",  # nosec B108
           "PYTHONHOME": "/tmp/.mount/usr",  # nosec B108
           "SSH_AUTH_SOCK": "/run/ssh"}
_BLOCKED = []


def setUpModule():
    def refuse(*args, **kwargs):
        raise AssertionError("a real program would run")

    for name in ("run", "Popen"):
        _BLOCKED.append(mock.patch.object(subprocess, name, refuse))
        _BLOCKED[-1].start()


def tearDownModule():
    while _BLOCKED:
        _BLOCKED.pop().stop()


class FakeProgram:
    """Stands in for ``subprocess.run`` of one keyring program: records each call; ``fail`` is what the next calls do
    instead: ``(exit code, stderr)`` or an exception to raise."""

    def __init__(self):
        self.entries, self.calls, self.fail = {}, [], None

    def __call__(self, argv, *, input, capture_output, timeout, env):
        self.calls.append(types.SimpleNamespace(argv=argv, input=input, timeout=timeout, env=env))
        assert capture_output
        fail = self.fail(argv) if callable(self.fail) else self.fail
        if isinstance(fail, Exception):
            raise fail
        code, out, err = (fail[0], "", fail[1]) if fail else self.answer(argv, input.decode("ascii"))
        return subprocess.CompletedProcess(argv, code, out.encode(), err.encode())


class FakeSecretTool(FakeProgram):
    """``locked``: as the real one, ``clear`` leaves locked entries, ``lookup`` unlocks them unless the user closes
    the prompt (``dismissed``), then as if there were none, and ``search`` lists them locked too."""

    locked = dismissed = False

    def answer(self, argv, data):
        action, rest = argv[1], argv[2:]
        if action == "store":
            assert rest.pop(0).startswith("--label="), argv
        attributes = tuple(rest)
        assert len(attributes) % 2 == 0, argv
        if action == "store":
            self.entries[attributes] = data
            return 0, "", ""
        if action == "clear":
            if not self.locked:
                self.entries.pop(attributes, None)
            return 0, "", ""
        if action == "search":
            return 0, "[/1]\nlabel = MaxFCAgent API key\n" if attributes in self.entries else "", ""
        assert action == "lookup", argv
        if self.locked and self.dismissed:
            return 1, "", ""
        self.locked = False
        return (0, self.entries[attributes], "") if attributes in self.entries else (1, "", "")


class FakeSecurity(FakeProgram):
    def answer(self, argv, data):
        if argv[1:] == ["-i"]:
            assert data.endswith("\n") and data.count("\n") == 1, data
            command = split_security_line(data[:-1])
            assert command[:2] == ["add-generic-password", "-U"], command
            options = dict(zip(command[2::2], command[3::2]))
            assert set(options) == {"-s", "-a", "-w"}, command
            self.entries[options["-s"], options["-a"]] = options["-w"]
            return 0, "", ""
        entry = (argv[argv.index("-s") + 1], argv[argv.index("-a") + 1])
        if entry not in self.entries:
            return 44, "", "security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain."
        if argv[1] == "find-generic-password":
            assert "-w" in argv, argv
            return 0, self.entries[entry] + "\n", ""
        assert argv[1] == "delete-generic-password", argv
        del self.entries[entry]
        return 0, "keychain: ...", ""


def split_security_line(line):
    """The words of a `security -i` line: in double quotes a backslash takes the next character as it is."""
    words, word, quoted, chars = [], None, False, iter(line)
    for char in chars:
        if char == "\\":
            word = (word or "") + next(chars)
        elif char == '"':
            quoted, word = not quoted, word or ""
        elif char == " " and not quoted:
            if word is not None:
                words.append(word)
            word = None
        else:
            word = (word or "") + char
    assert not quoted, line
    return words + ([word] if word is not None else [])


class FakeAdvapi32:
    """The four functions over ``entries`` {target: fields}; ``error`` makes every call fail with that code."""

    def __init__(self):
        self.entries, self.error, self.code, self.given, self.freed = {}, None, 0, [], []

        def fails(code):
            self.code = code
            return 0

        def write(credential, flags):
            if self.error:
                return fails(self.error)
            c = credential._obj
            assert flags == 0
            self.entries[c.TargetName] = {
                "Type": c.Type, "Persist": c.Persist, "Flags": c.Flags, "AttributeCount": c.AttributeCount,
                "blob": ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize)}
            return 1

        def read(target, kind, flags, out):
            if self.error or target not in self.entries:
                return fails(self.error or 1168)
            assert (kind, flags) == (1, 0)
            blob = self.entries[target]["blob"]
            c = keyring_store.CREDENTIALW()
            c.CredentialBlobSize = len(blob)
            c.CredentialBlob = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
            self.given.append(c)
            out._obj.contents = c
            return 1

        def delete(target, kind, flags):
            if self.error or target not in self.entries:
                return fails(self.error or 1168)
            assert (kind, flags) == (1, 0)
            del self.entries[target]
            return 1

        def free(pointer):
            self.freed.append(ctypes.addressof(pointer.contents))

        self.CredWriteW, self.CredReadW, self.CredDeleteW, self.CredFree = write, read, delete, free


def chain_text(exc):
    """All an exception shows, with every exception it holds."""
    parts, seen = [], set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        parts += [str(exc), repr(exc), repr(exc.args), repr(vars(exc)), "".join(traceback.format_exception(exc))]
        for held in (exc.__cause__, exc.__context__):
            if held is not None:
                parts.append(chain_text(held))
        exc = exc.__context__
    return "\n".join(parts)


class StoreTest(unittest.TestCase):
    platform = "linux"

    def setUp(self):
        self.memory = {}
        self.program = FakeSecretTool()
        self.found = True
        self.store = self.new_store()

    def new_store(self):
        return KeyStore(platform=self.platform, which=lambda name: "/usr/bin/" + name if self.found else None,
                        run=self.program, environ={**ENVIRON, **DROPPED}, memory=self.memory)

    def refused(self, call, *args):
        """The message of the KeyStoreError ``call`` raises, checked not to hold a key anywhere."""
        with self.assertRaises(KeyStoreError) as caught:
            call(*args)
        self.assert_no_key(chain_text(caught.exception))
        return str(caught.exception)

    def assert_no_key(self, text):
        for key in (KEY, NEW_KEY, KEY.replace("\\", "\\\\").replace('"', '\\"'), repr(KEY)[1:-1]):
            self.assertNotIn(key, text)

    def assert_no_key_outside_stdin(self):
        self.assertTrue(self.program.calls)
        for call in self.program.calls:
            self.assert_no_key("\n".join(call.argv))
            self.assert_no_key("\n".join("%s=%s" % item for item in call.env.items()))


class CommonRules:
    """What every system does the same; ``break_keyring`` makes the fake keyring fail with an error."""

    def break_keyring(self):
        self.program.fail = (1, "the keyring is locked")
        return "the keyring is locked"

    def mend_keyring(self):
        self.program.fail = None

    def entries(self):
        return self.program.entries

    def test_a_saved_key_is_read_back_from_the_keyring(self):
        self.assertIsNone(self.store.save(ID, URL, KEY))
        self.assertEqual(self.memory, {})
        self.assertEqual(self.new_store().read(ID, URL), KEY)
        self.assertEqual(self.store.where(ID, URL), KEYRING)

    def test_no_key_is_not_an_error(self):
        self.assertIsNone(self.store.read(ID, URL))
        self.assertIsNone(self.store.where(ID, URL))
        self.assertIsNone(self.store.delete(ID))

    def test_a_save_replaces_the_key_of_its_provider_only(self):
        self.store.save(ID, URL, KEY)
        self.store.save(OTHER_ID, URL, KEY)
        self.store.save(ID, "https://openrouter.ai/api/v1", NEW_KEY)
        self.assertIsNone(self.store.read(ID, URL))
        self.assertEqual(self.store.read(ID, "https://openrouter.ai/api/v1"), NEW_KEY)
        self.assertEqual(self.store.read(OTHER_ID, URL), KEY)
        self.assertEqual(len(self.entries()), 2)

    def test_a_delete_removes_the_key_of_its_provider_only(self):
        self.store.save(ID, URL, KEY)
        self.store.save(OTHER_ID, URL, KEY)
        self.assertIsNone(self.store.delete(ID))
        self.assertIsNone(self.store.read(ID, URL))
        self.assertEqual(self.store.read(OTHER_ID, URL), KEY)
        self.assertEqual(len(self.entries()), 1)

    def test_a_key_is_given_only_to_its_origin(self):
        self.store.save(ID, URL, KEY)
        for same in ("https://api.deepseek.com:443/other?x=1", "HTTPS://API.DeepSeek.com"):
            self.assertEqual(self.store.read(ID, same), KEY, same)
        for other in ("http://api.deepseek.com/v1", "https://api.deepseek.com:8443/v1", "https://deepseek.com/v1",
                      "https://api.deepseek.com.evil.org/v1", "https://api.deepseek.com@evil.org/v1",
                      "http://api.deepseek.com:443/v1"):
            self.assertIsNone(self.store.read(ID, other), other)
            self.assertIsNone(self.store.where(ID, other), other)

    def test_a_failing_keyring_keeps_the_key_in_memory_until_a_save_reaches_it(self):
        reason = self.break_keyring()
        note = self.store.save(ID, URL, KEY)
        self.assertEqual(note, SESSION_ONLY % reason)
        self.assertEqual(self.entries(), {})
        self.assertEqual(self.store.where(ID, URL), SESSION)
        self.assertEqual(self.new_store().read(ID, URL), KEY)  # the same process: another store sees it
        self.assertIsNone(self.store.read(ID, "https://evil.org/v1"))
        self.assert_no_key(repr(self.memory) + repr(self.store) + repr(vars(self.store)))
        self.mend_keyring()
        self.assertIsNone(self.store.save(ID, URL, NEW_KEY))
        self.assertEqual(self.memory, {})
        self.assertEqual(self.store.where(ID, URL), KEYRING)
        self.assertEqual(self.store.read(ID, URL), NEW_KEY)

    def test_the_key_in_memory_wins_over_an_older_one_in_the_keyring(self):
        self.store.save(ID, "https://old.example/v1", KEY)
        self.break_keyring()
        self.store.save(ID, URL, NEW_KEY)
        self.mend_keyring()
        self.assertEqual(self.store.read(ID, URL), NEW_KEY)
        self.assertIsNone(self.store.read(ID, "https://old.example/v1"))

    def test_an_error_is_told_from_no_key(self):
        self.store.save(ID, URL, KEY)
        reason = self.break_keyring()
        for call in (self.store.read, self.store.where):
            self.assertEqual(self.refused(call, ID, URL), "The system keyring could not be read (%s)." % reason)
        self.assertEqual(self.refused(self.store.delete, ID),
                         "The key could not be removed from the system keyring (%s)." % reason)
        self.mend_keyring()
        self.assertEqual(self.store.read(ID, URL), KEY)

    def test_a_failed_delete_still_drops_the_key_in_memory(self):
        self.break_keyring()
        self.store.save(ID, URL, KEY)
        self.refused(self.store.delete, ID)
        self.assertEqual(self.memory, {})


class ProgramRules(CommonRules):
    """The rules of the systems whose keyring is a program."""

    def test_the_key_goes_only_through_stdin(self):
        self.store.save(ID, URL, KEY)
        self.store.read(ID, URL)
        self.store.delete(ID)
        self.assert_no_key_outside_stdin()

    def test_the_program_gets_a_minimal_environment_and_a_time_out(self):
        self.store.save(ID, URL, KEY)
        self.store.delete(ID)
        for call in self.program.calls:
            self.assertEqual(call.env, ENVIRON)
            self.assertEqual(call.timeout, 120)

    def test_a_time_out_is_an_error_without_the_programs_output(self):
        self.store.save(ID, URL, KEY)
        self.program.fail = subprocess.TimeoutExpired(["x"], 120, output=KEY.encode(), stderr=KEY.encode())
        self.assertEqual(self.refused(self.store.read, ID, URL),
                         "The system keyring could not be read (timed out after 120 seconds).")
        self.refused(self.store.delete, ID)
        note = self.store.save(ID, URL, NEW_KEY)
        self.assertEqual(note, SESSION_ONLY % "timed out after 120 seconds")
        self.assertEqual(self.store.where(ID, URL), SESSION)

    def test_a_program_that_does_not_start_is_an_error(self):
        self.program.fail = PermissionError(13, "Permission denied")
        self.assertEqual(self.store.save(ID, URL, KEY), SESSION_ONLY % "Permission denied")
        self.refused(self.store.delete, ID)

    def test_a_missing_program_keeps_the_key_in_memory_and_says_why(self):
        self.found = False
        self.assertEqual(self.store.save(ID, URL, KEY), SESSION_ONLY % self.missing)
        self.assertEqual(self.store.read(ID, URL), KEY)
        self.assertEqual(self.program.calls, [])
        self.assertIn(self.missing, self.refused(self.store.delete, ID))
        self.assertIn(self.missing, self.refused(self.store.read, ID, URL))

    def test_the_programs_error_is_shown_cut_and_without_the_key(self):
        escaped = KEY.replace("\\", "\\\\").replace('"', '\\"')
        self.program.fail = (1, "bad %s\n or %s\n" % (KEY, escaped) + "x" * 5000)
        note = self.store.save(ID, URL, KEY)
        self.assert_no_key(note)
        self.assertIn("(bad *** or *** xxx", note)
        self.assertLess(len(note), 350)
        self.program.fail = (1, "x" * 190 + KEY)  # the cut falls inside the key: none of it is left
        self.assertNotIn("sk-", self.store.save(ID, URL, KEY))

    def test_a_failure_without_a_message_gives_the_exit_code(self):
        self.program.fail = lambda argv: (7, "") if argv[1] in ("store", "-i") else None
        self.assertEqual(self.store.save(ID, URL, KEY), SESSION_ONLY % "exit code 7")

    def test_a_save_that_did_not_reach_the_keyring_is_not_believed(self):
        self.program.fail = lambda argv: (0, "") if argv[1] in ("store", "-i") else None  # success, nothing kept
        self.assertEqual(self.store.save(ID, URL, KEY), SESSION_ONLY % NOT_READ_BACK)
        self.assertEqual(self.store.where(ID, URL), SESSION)


class LinuxTests(ProgramRules, StoreTest):
    missing = NO_SECRET_TOOL

    def test_the_secret_tool_calls(self):
        self.store.save(ID, "https://API.deepseek.com/v1", KEY)
        attributes = ["application", "maxfcagent", "provider", ID]
        store, lookup = self.program.calls
        self.assertEqual(store.argv, ["/usr/bin/secret-tool", "store", "--label=MaxFCAgent API key", *attributes])
        self.assertEqual(store.input, ("https://api.deepseek.com:443 " + KEY).encode())  # no new line at the end
        self.assertEqual((lookup.argv, lookup.input), (["/usr/bin/secret-tool", "lookup", *attributes], b""))
        self.program.calls.clear()
        self.store.delete(ID)
        self.assertEqual([call.argv[1:] for call in self.program.calls],
                         [["clear", *attributes], ["lookup", *attributes], ["search", *attributes]])

    def test_a_closed_unlock_prompt_is_not_taken_for_no_key(self):
        self.store.save(ID, URL, KEY)
        self.program.locked = self.program.dismissed = True
        self.assertEqual(self.refused(self.store.read, ID, URL),
                         "The system keyring could not be read (it is locked).")
        self.assertEqual(self.refused(self.store.delete, ID),
                         "The key could not be removed from the system keyring (it is locked).")
        self.assertEqual(len(self.program.entries), 1)

    def test_a_delete_removes_an_entry_that_was_locked(self):
        self.store.save(ID, URL, KEY)
        self.program.locked = True  # clear leaves it, without an error, until the look-up unlocks it
        self.store.delete(ID)
        self.assertEqual(self.program.entries, {})

    def test_an_entry_changed_outside_gives_no_key_a_header_cannot_carry(self):
        self.store.save(ID, URL, KEY)
        [attributes] = self.program.entries
        origin = self.program.entries[attributes].split(" ")[0]
        for key in ("k\r\nX: y", "k\u00f1", ""):
            with self.subTest(key=key):
                self.program.entries[attributes] = "%s %s" % (origin, key)
                self.assertIsNone(self.store.read(ID, URL))

    def test_a_delete_that_leaves_the_key_is_an_error(self):
        self.store.save(ID, URL, KEY)
        self.program.fail = lambda argv: (0, "") if argv[1] == "clear" else None
        self.assertEqual(self.refused(self.store.delete, ID),
                         "The key could not be removed from the system keyring (it is still there).")


class MacTests(ProgramRules, StoreTest):
    platform = "darwin"
    missing = "security was not found"

    def setUp(self):
        super().setUp()
        self.program = FakeSecurity()
        self.store = self.new_store()

    def test_the_security_calls(self):
        self.store.save(ID, URL, 'a\\b"c')
        self.store.delete(ID)
        add, find, delete, _ = self.program.calls
        self.assertEqual(add.argv, ["/usr/bin/security", "-i"])
        self.assertEqual(add.input.decode(), 'add-generic-password -U -s "MaxFCAgent" -a "%s" '
                                             '-w "https://api.deepseek.com:443 a\\\\b\\"c"\n' % ID)
        self.assertEqual(find.argv[1:], ["find-generic-password", "-s", "MaxFCAgent", "-a", ID, "-w"])
        self.assertEqual(delete.argv[1:], ["delete-generic-password", "-s", "MaxFCAgent", "-a", ID])

    def test_a_key_cannot_add_words_to_the_command(self):
        for key in ('x" -T "/bin/evil', "x\\", 'x\\" -A', "x' -A '"):
            self.assertIsNone(self.store.save(ID, URL, key))
            self.assertEqual(self.store.read(ID, URL), key)

    def test_a_command_longer_than_a_security_line_is_not_sent(self):
        """`security -i` reads lines of up to 4095 bytes: it would take the rest of the key for another command."""
        room = 4095 - len('add-generic-password -U -s "MaxFCAgent" -a "%s" -w "https://api.deepseek.com:443 "\n' % ID)
        self.assertIsNone(self.store.save(ID, URL, "k" * room))
        self.program.calls.clear()
        for key in ("k" * (room + 1), "k" * (room - 1) + '"'):  # the escape counts
            self.assertEqual(self.store.save(ID, URL, key), SESSION_ONLY % "the key is too long for it")
        self.assertEqual(self.program.calls, [])


class WindowsTests(CommonRules, StoreTest):
    platform = "win32"

    def setUp(self):
        super().setUp()
        self.dll = FakeAdvapi32()
        self.store = self.new_store()

    def new_store(self):
        return KeyStore(platform="win32", which=None, run=None, environ={}, memory=self.memory,
                        advapi32=getattr(self, "dll", None) or FakeAdvapi32(), last_error=lambda: self.dll.code)

    def break_keyring(self):
        self.dll.error = 1312  # ERROR_NO_SUCH_LOGON_SESSION
        return "Windows error 1312"

    def mend_keyring(self):
        self.dll.error = None

    def entries(self):
        return self.dll.entries

    def test_the_credential(self):
        self.store.save(ID, URL, KEY)
        self.assertEqual(self.dll.entries, {"MaxFCAgent/" + ID: {
            "Type": 1, "Persist": 2, "Flags": 0, "AttributeCount": 0,
            "blob": ("https://api.deepseek.com:443 " + KEY).encode()}})

    def test_the_structure_has_the_layout_of_windows(self):
        self.assertEqual([name for name, _ in keyring_store.CREDENTIALW._fields_], [
            "Flags", "Type", "TargetName", "Comment", "LastWritten", "CredentialBlobSize", "CredentialBlob", "Persist",
            "AttributeCount", "Attributes", "TargetAlias", "UserName"])
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(ctypes.sizeof(keyring_store.CREDENTIALW), 80)
            self.assertEqual([getattr(keyring_store.CREDENTIALW, name).offset for name in (
                "TargetName", "LastWritten", "CredentialBlobSize", "CredentialBlob", "Persist", "UserName")],
                [8, 24, 32, 40, 48, 72])

    def test_the_functions_have_their_types(self):
        """Without them ctypes would cut a 64-bit pointer to an int."""
        for name in ("CredWriteW", "CredReadW", "CredDeleteW", "CredFree"):
            self.assertTrue(getattr(self.dll, name).argtypes, name)

    def test_what_windows_gave_is_freed(self):
        self.store.save(ID, URL, KEY)
        self.store.read(ID, URL)
        self.assertEqual(self.dll.freed, [ctypes.addressof(c) for c in self.dll.given])
        self.assertEqual(len(self.dll.freed), 2)

    def test_the_size_limit(self):
        room = 2560 - len("https://api.deepseek.com:443 ")
        self.assertIsNone(self.store.save(ID, URL, "k" * room))
        self.assertEqual(self.store.save(ID, URL, "n" * (room + 1)), SESSION_ONLY % "the key is too long for it")
        self.assertEqual(self.store.read(ID, URL), "n" * (room + 1))


class RefusedInputTests(StoreTest):
    def test_white_space_around_a_key_is_dropped(self):
        self.store.save(ID, URL, " \t%s\r\n" % KEY)
        self.assertEqual(self.store.read(ID, URL), KEY)

    def test_a_key_no_header_can_carry_is_refused_and_the_old_one_stays(self):
        self.store.save(ID, URL, KEY)
        self.program.calls.clear()
        for key in ("", " \n"):
            self.assertEqual(self.refused(self.store.save, ID, URL, key), "The API key is empty.")
        for char in ("\n", "\r", "\0", "\t", "\x7f", "\x1b", "ñ", "​", "\ud800"):
            message = self.refused(self.store.save, ID, URL, NEW_KEY + char + "x")
            self.assertEqual(message, "The API key was not saved: it has a line break, a control character or a "
                                      "character that is not ASCII. Copy it again from your provider.")
        self.assertEqual((self.program.calls, self.memory), ([], {}))
        self.assertEqual(self.store.read(ID, URL), KEY)

    def test_an_address_without_an_origin_is_refused(self):
        for url in ("", "api.deepseek.com", "ftp://api.deepseek.com", "https://", "https://a:99999", "https://a:b",
                    "https://[::1", "https://a b/", "https://ñ.org",
                    "https://evil.com\\@good.com", "https://good.com\\.evil.com"):
            for call in ((self.store.save, ID, url, KEY), (self.store.read, ID, url)):
                self.assertEqual(self.refused(*call), "The provider's address must be http:// or https:// followed by "
                                                      "a server name.", url)
        self.assertEqual((self.program.calls, self.memory), ([], {}))

    def test_a_local_address_is_an_origin(self):
        for url in ("http://localhost:11434/v1", "http://[::1]:11434/v1", "http://127.0.0.1/v1"):
            self.store.save(ID, url, KEY)
            self.assertEqual(self.store.read(ID, url), KEY)

    def test_an_id_that_could_be_an_option_or_another_entry_is_refused(self):
        for bad in ("", "-x", "a b", "a\nb", 'a"b', "a\0", "ñ", "x" * 200):
            for call in ((self.store.save, bad, URL, KEY), (self.store.read, bad, URL), (self.store.delete, bad)):
                with self.assertRaises(ValueError) as caught:
                    call[0](*call[1:])
                self.assert_no_key(chain_text(caught.exception))
        self.assertEqual(self.program.calls, [])


class DefaultsTests(unittest.TestCase):
    def test_stores_share_the_memory_of_the_process(self):
        with mock.patch.object(keyring_store, "_SESSION_KEYS", {}):
            stores = [KeyStore(platform="linux", which=lambda name: None) for _ in range(2)]
            stores[0].save(ID, URL, KEY)
            self.assertEqual(stores[1].read(ID, URL), KEY)

    def test_the_real_program_is_blocked_here(self):
        with self.assertRaisesRegex(AssertionError, "a real program would run"):
            KeyStore(platform="linux", which=lambda name: "/usr/bin/" + name).read(ID, URL)


if __name__ == "__main__":
    unittest.main()
