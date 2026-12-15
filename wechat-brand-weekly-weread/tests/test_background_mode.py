"""Regression checks for visible-window and login fallback behavior."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import weekly
from weekly_browser import Browser, BrowserAccessError, upstream


class BackgroundModeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory=Path(self.temporary.name)

    def arguments(self,command='scan',*options):
        positional=['pilot.json'] if command!='login' else []
        return weekly.parser().parse_args([command,*positional,'--browser-path',sys.executable,*options])

    def test_default_collection_launches_headless(self):
        for command in ('scan','verify'):
            args=self.arguments(command)
            browser=Browser(args,self.directory)
            browser.runtime.profile=self.directory/command
            process=Mock()
            with patch.object(upstream,'cdp_available',return_value=True),patch.object(upstream.subprocess,'Popen',return_value=process) as launch:
                browser.manager.start()
            self.assertIn('--headless=new',launch.call_args.args[0])
            self.assertTrue(args.headless)

    def test_visible_modes_require_explicit_commands_or_flags(self):
        self.assertFalse(self.arguments('scan','--headed').headless)
        self.assertFalse(self.arguments('verify','--headed').headless)
        self.assertFalse(self.arguments('login').headless)

    def test_background_cannot_attach_to_a_visible_existing_browser(self):
        with self.assertRaisesRegex(ValueError,'explicit --headed'):
            Browser(self.arguments('scan','--cdp-port','9222'),self.directory)

    async def test_expired_login_stops_without_starting_interactive_login(self):
        browser=Browser(self.arguments(),self.directory)
        browser.page=Mock(navigate=AsyncMock())
        browser.wait_for_session=AsyncMock(return_value={'authenticated':False,'loggedOut':True})
        with patch.object(upstream,'ensure_login',new_callable=AsyncMock) as interactive:
            with self.assertRaises(BrowserAccessError) as error:
                await browser.login()
        self.assertEqual(error.exception.state,'login_required')
        interactive.assert_not_awaited()

    async def test_unknown_session_does_not_assume_login_or_show_a_window(self):
        browser=Browser(self.arguments(),self.directory)
        browser.page=Mock(navigate=AsyncMock())
        browser.wait_for_session=AsyncMock(return_value={})
        with patch.object(upstream,'ensure_login',new_callable=AsyncMock) as interactive:
            with self.assertRaises(BrowserAccessError) as error:
                await browser.login()
        self.assertEqual(error.exception.state,'session_unknown')
        interactive.assert_not_awaited()

    async def test_background_refuses_interactive_login(self):
        browser=Browser(self.arguments(),self.directory)
        with self.assertRaisesRegex(ValueError,'explicit visible login'):
            await browser.login_interactive()

    async def test_disconnected_page_still_releases_owned_background_browser(self):
        browser=Browser(self.arguments(),self.directory)
        browser.manager.started=True
        browser.manager.close=AsyncMock()
        browser.page=Mock()
        browser.page.__aexit__=AsyncMock(side_effect=RuntimeError('page disconnected'))
        with self.assertRaisesRegex(RuntimeError,'page disconnected'):
            await browser.__aexit__(None,None,None)
        browser.manager.close.assert_awaited_once()

    async def test_startup_failure_is_not_reported_as_missing_login(self):
        for failure in (SystemExit('CDP endpoint unavailable'),PermissionError('Access is denied')):
            with self.subTest(failure=type(failure).__name__):
                browser=Browser(self.arguments(),self.directory)
                browser.manager.start=Mock(side_effect=failure)
                browser.manager.close=AsyncMock()
                browser.login=AsyncMock()
                with self.assertRaises(BrowserAccessError) as error:
                    await browser.__aenter__()
                self.assertEqual(error.exception.state,'browser_start_failed')
                browser.manager.start.assert_called_once()
                browser.manager.close.assert_awaited_once()
                browser.login.assert_not_awaited()

    async def test_startup_failure_preserves_project_and_checkpoint(self):
        from weekly_data import prepare,load_run
        from openpyxl import Workbook
        source=self.directory/'projects.xlsx'
        book=Workbook();book.active.title='Sheet1'
        book.active.append(['项目']);book.active.append(['示例香米']);book.save(source)
        args=self.arguments();args.run=str(self.directory/'run.json')
        run=prepare(source,args.run,'Sheet1','项目',1,None,0)
        original_scope=run['scopeDigest'];original_window=dict(run['window'])
        with patch.object(upstream.BrowserManager,'start',side_effect=PermissionError('Access is denied')):
            with self.assertRaises(BrowserAccessError):
                await weekly.browser_command(args,run)
        saved=load_run(args.run)
        self.assertEqual(saved['scopeDigest'],original_scope)
        self.assertEqual(saved['window'],original_window)
        self.assertEqual(saved['projects'][0]['status'],'blocked')
        self.assertEqual(saved['projects'][0]['scan']['state'],'browser_start_failed')
        self.assertEqual(saved['candidates'],{})
        self.assertIsNone(saved['collectionEndedAt'])

    def test_verification_overlay_stops_even_if_old_cards_remain(self):
        with self.assertRaises(weekly.AccessGate) as error:
            weekly.Worker.check_state({'verification':True,'cards':[{'title':'old rendered row'}]})
        self.assertEqual(error.exception.state,'verification_required')


if __name__=='__main__':unittest.main()
