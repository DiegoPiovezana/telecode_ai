"""Escolha de destino com navegador e área de transferência simulados."""

import asyncio
import ctypes
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from core.desktop import check_visible
from core.desktop_rpc import DesktopError
from core.login_clipboard import COPY_SECONDS, clear_login, copy_login
from core.usage_rpc import EnrollmentRPC, login_destinations, open_login


URL = "https://auth.openai.com/oauth/authorize?state=teste"


class LoginOptions(unittest.IsolatedAsyncioTestCase):
    def test_known_browsers_are_private_and_no_arbitrary_path_or_shell_is_accepted(self):
        with (tempfile.TemporaryDirectory() as root,
              patch.dict(os.environ, {"ProgramFiles": root, "TELEGRAM_BOT_TOKEN": "fake"}, clear=True),
              patch("core.usage_rpc.subprocess.Popen") as start):
            self.assertEqual(list(login_destinations()), ["copy"])
            with patch("pathlib.Path.is_file", return_value=True), patch("core.usage_rpc.default_browser", return_value="chrome"):
                self.assertEqual(list(login_destinations()), ["normal_edge", "normal_chrome", "normal_firefox", "normal_brave",
                                                                  "private_chrome", "copy"])
                for dest, exe, flag in (("edge", "msedge.exe", "--inprivate"),
                                        ("chrome", "chrome.exe", "--incognito"),
                                        ("firefox", "firefox.exe", "-private-window"),
                                        ("brave", "brave.exe", "--incognito")):
                    with self.subTest(dest):
                        with patch("core.usage_rpc.default_browser", return_value=dest):
                            open_login(URL, "private_" + dest)
                        args, kwargs = start.call_args
                        self.assertEqual(Path(args[0][0]).name, exe)
                        self.assertIn(flag, args[0])
                        self.assertEqual(args[0][-1], URL)
                        self.assertFalse(kwargs.get("shell"))
                        self.assertNotIn("TELEGRAM_BOT_TOKEN", kwargs["env"])
                        open_login(URL, "normal_" + dest)
                        self.assertNotIn(flag, start.call_args.args[0])
                        self.assertEqual(Path(start.call_args.args[0][0]).name, exe)
                with self.assertRaises(DesktopError):
                    open_login(URL, "private_edge")
                with self.assertRaises(DesktopError):
                    open_login(URL, "C:/personal/bin.exe")
            with self.assertRaises(DesktopError):
                open_login(URL, "edge")
            self.assertEqual(start.call_count, 8)

    def test_windows_default_fails_closed_for_unknown_associations(self):
        from core.usage_rpc import default_browser
        with patch("winreg.OpenKey"), patch("winreg.QueryValueEx") as read:
            for prog, expected in (("ChromeHTML", "chrome"), ("MSEdgeHTM", "edge"),
                                   ("FirefoxURL-ABCD", "firefox"), ("BraveHTML", "brave"),
                                   ("CustomHTML", None)):
                read.return_value = (prog, 1)
                self.assertEqual(default_browser(), expected)
            self.assertFalse(any(k.startswith("private_") for k in login_destinations()))
            with self.assertRaises(DesktopError):
                open_login(URL, "private_chrome")

    def test_only_official_links_reach_pc_and_cannot_be_echoed_in_history(self):
        with (patch("core.usage_rpc.copy_login", return_value=37) as copy,
              patch("core.usage_rpc.subprocess.Popen") as launch):
            for url in ("https://auth.openai.com.example.test/login", "https://joe@auth.openai.com/login",
                        "http://auth.openai.com/test", "https://chatgpt.com:4433/test", URL + "\n",
                        URL + "\\test", URL + " --new-window", "file:///example", None):
                with self.subTest(url), self.assertRaises(DesktopError):
                    open_login(url, "copy")
            copy.assert_not_called()
            self.assertEqual(open_login(URL, "copy"), 37)
            copy.assert_called_once_with(URL)
            launch.assert_not_called()
        with self.assertRaises(DesktopError) as error:
            check_visible("link " + URL)
        self.assertNotIn(URL, str(error.exception))

    def test_copy_excludes_windows_history_and_cleanup_preserves_subsequent_clipboard(self):
        user, kernel = MagicMock(), MagicMock()
        user.RegisterClipboardFormatW.return_value = 111
        user.GetClipboardSequenceNumber.return_value = 37
        data = ctypes.create_string_buffer(512)
        kernel.GlobalLock.return_value = ctypes.addressof(data)
        with patch("core.login_clipboard._apis", return_value=(user, kernel)):
            serial = copy_login(URL)
            user.RegisterClipboardFormatW.assert_called_once_with("ExcludeClipboardContentFromMonitorProcessing")
            self.assertEqual([x.args[0] for x in user.SetClipboardData.call_args_list], [111, 13])
            self.assertEqual(data.raw.decode("utf-16-le").rstrip("\0"), URL)
            kernel.GlobalFree.assert_not_called()
            user.GetClipboardSequenceNumber.return_value = 38
            clear_login(serial)
            user.EmptyClipboard.assert_called_once()
            clear_login(38)
            self.assertEqual(user.EmptyClipboard.call_count, 2)
            self.assertEqual(user.CloseClipboard.call_count, 3)
            self.assertEqual(user.DestroyWindow.call_count, 3)

    def test_exclusion_required_before_copying_the_link(self):
        user, kernel = MagicMock(), MagicMock()
        user.SetClipboardData.return_value = None
        with (patch("core.login_clipboard._apis", return_value=(user, kernel)),
              patch("core.login_clipboard.ctypes.memmove"), self.assertRaises(DesktopError) as failure):
            copy_login(URL)
        self.assertNotIn(URL, str(failure.exception))
        self.assertEqual(user.SetClipboardData.call_count, 1)
        self.assertNotEqual(user.SetClipboardData.call_args.args[0], 13)
        kernel.GlobalFree.assert_called_once()
        user.CloseClipboard.assert_called_once()

    async def test_link_cleanup_on_login_cancellation_and_success(self):
        for cancel in (True, False):
            with self.subTest(cancel):
                notice = AsyncMock()
                rpc = EnrollmentRPC(MagicMock())
                rpc._request = AsyncMock(side_effect=[{"account": None}, {"authUrl": URL, "loginId": "first"}])
                rpc._receive = AsyncMock(return_value={"method": "account/login/completed",
                                                       "params": {"loginId": "first", "success": True}})
                if cancel:
                    rpc._receive.side_effect = asyncio.CancelledError()
                with (patch("core.usage_rpc.copy_login", return_value=37),
                      patch("core.usage_rpc.clear_login") as clear,
                      patch.object(asyncio.get_running_loop(), "call_later") as timer):
                    if cancel:
                        with self.assertRaises(asyncio.CancelledError):
                            await rpc.sign_in("copy", on_copied=notice)
                    else:
                        await rpc.sign_in("copy", on_copied=notice)
                    notice.assert_awaited_once_with()
                    timer.assert_called_once_with(COPY_SECONDS, clear, 37)
                    timer.return_value.cancel.assert_called_once()
                    clear.assert_called_once_with(37)
