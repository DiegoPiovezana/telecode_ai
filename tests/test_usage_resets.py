import copy
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from config import Config
from core.codex_app_server import CodexAppServerClient
from core.usage_tracker import UsageTracker
from bot.handlers import usage_handlers as usage


def limits(used=42, count=2):
    return {'rateLimits': {'primary': {'usedPercent': used, 'windowDurationMins': 300, 'resetsAt': 9100},
                           'secondary': {'usedPercent': 91, 'windowDurationMins': 10080}},
            'rateLimitResetCredits': {'availableCount': count}}


class TestBriefUsage(unittest.TestCase):
    def test_percent_and_reset_countdown(self):
        self.assertEqual(UsageTracker.brief_usage(limits(), now=1000), '⏱ 5h: 42% usado · renova em 2h15')

    def test_never_mislabels_weekly_or_missing_data(self):
        self.assertEqual(UsageTracker.brief_usage(None), '⏱ 5h: indisponível')
        self.assertEqual(UsageTracker.brief_usage({'rateLimits': {'primary': {'usedPercent': 12, 'windowDurationMins': 10080}}}), '⏱ 5h: indisponível')
        self.assertEqual(UsageTracker.brief_usage({'rateLimits': {'primary': {'usedPercent': True, 'windowDurationMins': 300}}}), '⏱ 5h: indisponível')

    def test_exact_five_hour_window_can_be_secondary_or_in_bucket(self):
        self.assertIn('42%', UsageTracker.brief_usage({'rateLimitsByLimitId': {'codex': {'secondary': limits()['rateLimits']['primary']}}}))

    def test_expired_snapshot_is_not_inferred_to_be_zero(self):
        text = UsageTracker.brief_usage(limits(100), now=10000)
        self.assertIn('100% usado', text)
        self.assertIn('aguardando renovação', text)

    def test_native_redemption_requires_and_preserves_idempotency_key(self):
        client = CodexAppServerClient()
        client.send_request = MagicMock(return_value={'outcome': 'reset'})
        with self.assertRaises(ValueError):
            client.consume_reset_credit('')
        client.consume_reset_credit('attempt', 'credit')
        self.assertEqual(client.send_request.call_args.args, ('account/rateLimitResetCredit/consume', {'idempotencyKey': 'attempt', 'creditId': 'credit'}))


class TestBankedResets(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.state = {}
        def save(value):
            self.state = copy.deepcopy(value)
        for target in (patch.object(Config, 'load_state', side_effect=lambda: copy.deepcopy(self.state)),
                       patch.object(Config, 'save_state', side_effect=save),
                       patch.object(Config, 'is_user_allowed', return_value=True),
                       patch('bot.handlers.auth_handlers.account_change_in_progress', False)):
            target.start()
            self.addCleanup(target.stop)
        usage.reset_in_progress = False
        self.update = MagicMock()
        self.update.effective_user.id = 123
        self.update.effective_message.reply_text = AsyncMock()
        self.update.callback_query.answer = AsyncMock()
        self.client = MagicMock()
        self.client.read_account.return_value = {'account': {'email': 'owner@example.com'}}
        self.client.read_rate_limits.return_value = limits()
        self.client.consume_reset_credit.return_value = {'outcome': 'reset'}
        self.reply = AsyncMock()
        self.reply_patch = patch.object(usage, '_reply', self.reply)
        self.reply_patch.start()
        self.addCleanup(self.reply_patch.stop)
        self.context = MagicMock()

    async def panel(self):
        await usage.banked_reset_command(self.update, self.context, self.client)
        return next(iter(self.state['reset_attempts']))

    async def consume(self, key):
        self.update.callback_query.data = f'banked:use:{key}'
        await usage.banked_reset_callback(self.update, self.context, self.client)

    async def test_opening_panel_does_not_spend_and_reopening_reuses_attempt(self):
        key = await self.panel()
        self.assertEqual(key, await self.panel())
        self.client.consume_reset_credit.assert_not_called()
        self.assertIn('Disponíveis: 2', self.reply.call_args.args[1])

    async def test_duplicate_clicks_spend_once_and_refresh_actual_limits(self):
        key = await self.panel()
        self.client.read_rate_limits.return_value = limits(used=17, count=1)
        await self.consume(key)
        await self.consume(key)
        self.client.consume_reset_credit.assert_called_once_with(key)
        self.assertIn('17% usado', self.reply.call_args.args[1])
        self.assertIn('Renovações disponíveis: 1', self.reply.call_args.args[1])

    async def test_timeout_retry_uses_same_backend_key(self):
        key = await self.panel()
        self.client.consume_reset_credit.side_effect = [TimeoutError('uncertain'), {'outcome': 'alreadyRedeemed'}]
        await self.consume(key)
        self.assertNotIn('outcome', self.state['reset_attempts'][key])
        self.assertEqual(key, await self.panel())
        await self.consume(key)
        self.assertEqual(self.client.consume_reset_credit.call_args_list[0].args, (key,))
        self.assertEqual(self.client.consume_reset_credit.call_args_list[1].args, (key,))
        self.assertIn('já foi aplicada', self.reply.call_args.args[1])

    async def test_button_from_another_account_never_spends(self):
        key = await self.panel()
        self.client.read_account.return_value = {'account': {'email': 'other@example.com'}}
        await self.consume(key)
        self.client.consume_reset_credit.assert_not_called()
        self.assertIn('A conta mudou', self.reply.call_args.args[1])

    async def test_backend_no_credit_and_nothing_to_reset_are_not_success(self):
        for outcome, expected in [('noCredit', 'Nenhuma renovação'), ('nothingToReset', 'Nenhuma janela elegível')]:
            self.state = {}
            key = await self.panel()
            self.client.consume_reset_credit.return_value = {'outcome': outcome}
            await self.consume(key)
            self.assertIn(expected, self.reply.call_args.args[1])
            self.assertNotIn('✅', self.reply.call_args.args[1])

    async def test_unknown_count_cannot_create_a_redemption_button(self):
        self.client.read_rate_limits.return_value = {'rateLimits': {}}
        await usage.banked_reset_command(self.update, self.context, self.client)
        self.assertNotIn('reset_attempts', self.state)
        self.assertIn('indisponível', self.reply.call_args.args[1])


if __name__ == '__main__':
    unittest.main()
