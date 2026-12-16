import asyncio
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from config import Config
from bot.handlers import chat_handlers as chats
from bot.handlers import composer
from core.codex_app_server import CodexAppServerClient


class TestMultimodalProtocol(unittest.TestCase):
    def test_one_native_turn_contains_text_image_and_audio(self):
        client = CodexAppServerClient()
        client.send_request = MagicMock(return_value={})
        items = [{'type': 'text', 'text': 'Confira ambos'}, {'type': 'localImage', 'path': 'C:/photo.jpg'}, {'type': 'localAudio', 'path': 'C:/voice.ogg'}]
        client.start_turn('a', inputs=items, multi_agent=True)
        method, params = client.send_request.call_args.args
        self.assertEqual(method, 'turn/start')
        self.assertEqual(params['input'], items)
        self.assertIn('telegram_agents', params['additionalContext'])
        client.steer_turn('a', '', turn_id='turn-1', inputs=items)
        self.assertEqual(client.send_request.call_args.args[1]['input'], items)
        self.assertEqual(client.send_request.call_args.args[1]['expectedTurnId'], 'turn-1')

    def test_list_history_follows_server_cursor(self):
        client = CodexAppServerClient()
        client.send_request = MagicMock(side_effect=[{'data': [{'id': 'one'}], 'nextCursor': 'next'}, {'data': [{'id': 'two'}]}])
        self.assertEqual([item['id'] for item in client.list_threads(200)], ['one', 'two'])
        self.assertEqual(client.send_request.call_args.args[1]['cursor'], 'next')
        self.assertEqual(client.send_request.call_args.args[1]['sortKey'], 'updated_at')


class TestConversationUX(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.state = {'active_thread_id': 'a', 'active_chats': {'a': {'name': 'A'}, 'b': {'name': 'B'}}, 'drafts': {}}
        self.stack = []
        def save(state):
            self.state = copy.deepcopy(state)
        for target, kwargs in [(patch.object(Config, 'load_state', side_effect=lambda: copy.deepcopy(self.state)), {}), (patch.object(Config, 'save_state', side_effect=save), {}), (patch.object(chats, '_check_auth', return_value=True), {})]:
            target.start()
            self.addCleanup(target.stop)
        self.update = MagicMock()
        self.update.effective_user.id = 123
        self.update.effective_chat.id = 123
        self.update.message.caption = None
        self.update.message.reply_text = AsyncMock()
        self.update.callback_query.answer = AsyncMock()
        self.update.callback_query.edit_message_text = AsyncMock()
        self.update.callback_query.message.reply_text = AsyncMock()
        self.context = MagicMock()
        self.context.user_data = {}
        self.client = MagicMock()
        self.client.loaded_threads = {'a', 'b'}
        chats.active_streams.clear()
        chats.chat_queues.clear()
        chats.pending_actions.clear()
        composer._locks.clear()
        self.addCleanup(chats.active_streams.clear)
        self.addCleanup(chats.chat_queues.clear)
        self.addCleanup(chats.pending_actions.clear)
        self.addCleanup(chats.stream_messages.clear)

    async def test_navigation_does_not_edit_running_message(self):
        query = self.update.callback_query
        query.message.chat_id = 123
        query.message.message_id = 88
        chats.stream_messages.add((123, 88))
        await chats.safe_edit_text(query, 'Histórico B')
        query.edit_message_text.assert_not_awaited()
        query.message.reply_text.assert_awaited_once()

    async def test_legacy_permission_buttons_do_not_elevate_access(self):
        for callback in ('menu:settings', 'set:toggle_sandbox', 'set:toggle_approval'):
            with self.subTest(callback=callback):
                self.state.update(sandbox=Config.DEFAULT_SANDBOX, approval_policy=Config.DEFAULT_APPROVAL_POLICY)
                self.update.callback_query.data = callback
                await chats.chat_callback_query(self.update, self.context, self.client)
                self.assertEqual(self.state['sandbox'], 'workspace-write')
                self.assertEqual(self.state['approval_policy'], 'on-request')
                call = self.update.callback_query.edit_message_text.call_args
                self.assertIn('Escrita limitada ao projeto', call.args[0])
                callbacks = [button.callback_data for row in call.kwargs['reply_markup'].inline_keyboard for button in row]
                self.assertNotIn('set:toggle_sandbox', callbacks)
                self.assertNotIn('set:toggle_approval', callbacks)

    async def test_open_running_chat_does_not_resume_or_replace_execution(self):
        stream = {'is_complete': False, 'text': 'working'}
        chats.active_streams['b'] = stream
        self.client.read_thread.return_value = {'thread': {'id': 'b', 'name': 'B', 'turns': []}}
        await chats.open_conversation(self.update, self.context, self.client, 'b')
        self.client.resume_thread.assert_not_called()
        self.assertIs(chats.active_streams['b'], stream)
        self.assertEqual(self.state['active_thread_id'], 'b')

    async def test_draft_stays_bound_and_repeated_send_is_idempotent(self):
        await composer.stage_message(self.update, self.context, self.client, text='Primeira')
        await composer.stage_message(self.update, self.context, self.client, text='Segunda')
        did = next(iter(self.state['drafts']))
        self.state['active_thread_id'] = 'b'
        self.update.callback_query.data = f'draft:send:{did}'
        with patch.object(chats, 'execute_turn', new_callable=AsyncMock) as execute:
            await composer.composer_callback(self.update, self.context, self.client)
            await composer.composer_callback(self.update, self.context, self.client)
        execute.assert_awaited_once()
        self.assertEqual(execute.call_args.args[3], 'a')
        self.assertEqual(execute.call_args.kwargs['inputs'], [{'type': 'text', 'text': 'Primeira'}, {'type': 'text', 'text': 'Segunda'}])
        self.assertEqual(self.state['active_thread_id'], 'b')

    async def test_send_waits_for_attachment_then_preserves_native_audio(self):
        started, release = asyncio.Event(), asyncio.Event()
        async def download(custom_path):
            started.set()
            await release.wait()
            Path(custom_path).write_bytes(b'audio fixture')
        media = MagicMock(file_size=100, file_name='voice.ogg')
        self.context.bot.get_file = AsyncMock(return_value=MagicMock(download_to_drive=AsyncMock(side_effect=download)))
        with tempfile.TemporaryDirectory() as directory, patch.object(composer, 'BASE_DIR', Path(directory)):
            task = asyncio.create_task(composer.stage_message(self.update, self.context, self.client, media=media, kind='localAudio', suffix='.ogg'))
            await started.wait()
            did = next(iter(self.state['drafts']))
            self.update.callback_query.data = f'draft:send:{did}'
            with patch.object(chats, 'execute_turn', new_callable=AsyncMock) as execute:
                await composer.composer_callback(self.update, self.context, self.client)
                execute.assert_not_awaited()
                self.assertIn(did, self.state['drafts'])
                release.set()
                await task
                await composer.composer_callback(self.update, self.context, self.client)
                execute.assert_awaited_once()
                self.assertEqual(execute.call_args.kwargs['inputs'][0]['type'], 'localAudio')

    async def test_busy_submission_queues_complete_bundle_and_concurrent_execution_cannot_replace_stream(self):
        original = {'is_complete': False}
        chats.active_streams['a'] = original
        await composer.stage_message(self.update, self.context, self.client, text='Próximo turno')
        did = next(iter(self.state['drafts']))
        self.update.callback_query.data = f'draft:send:{did}'
        await composer.composer_callback(self.update, self.context, self.client)
        self.assertEqual(chats.pending_actions[did]['thread_id'], 'a')
        self.update.callback_query.data = f'qact:queue:{did}'
        await chats.chat_callback_query(self.update, self.context, self.client)
        self.assertEqual(chats.chat_queues['a'][0]['inputs'][0]['text'], 'Próximo turno')
        await chats.execute_turn(self.update, self.context, self.client, 'a', inputs=[{'type': 'text', 'text': 'Outra'}])
        self.assertIs(chats.active_streams['a'], original)
        self.assertEqual(len(chats.chat_queues['a']), 2)
        self.client.start_turn.assert_not_called()

    async def test_recent_history_merges_and_deduplicates_all_sources(self):
        self.client.list_threads.return_value = [{'id': 'remote', 'name': 'Mais recente', 'updatedAt': 500}, {'id': 'a', 'name': 'Título real', 'updatedAt': 400}]
        with patch.object(chats, 'get_recent_sessions', return_value=[{'id': 'a', 'thread_name': 'Antigo'}, {'id': 'indexed', 'thread_name': 'Índice', 'updated_at': 200}]):
            await chats.show_chats(self.update, self.context, self.client)
        rows = self.context.user_data['chat_list']
        self.assertEqual(rows[0]['id'], 'remote')
        self.assertEqual(sum(item['id'] == 'a' for item in rows), 1)
        self.assertEqual(next(item['name'] for item in rows if item['id'] == 'a'), 'Título real')
        self.assertIn('indexed', [item['id'] for item in rows])

    async def test_history_pages_keep_long_message_content(self):
        self.client.read_thread.return_value = {'thread': {'turns': [{'items': [{'type': 'agentMessage', 'text': 'A' * 2500 + 'FINAL'}]}]}}
        recent = await chats._context_text(self.client, 'a', 0)
        older = await chats._context_text(self.client, 'a', 1)
        self.assertIn('FINAL', recent)
        self.assertIn('A' * 2000, older)
        self.assertLessEqual(len(older), 3900)

    async def test_subagent_updates_are_scoped_to_parent(self):
        chats.register_stream_callbacks(self.client)
        chats.active_streams.update(a={'text': ''}, b={'text': ''})
        self.client.on_item_completed('a', {'type': 'collabAgentToolCall', 'receiverThreadIds': ['worker'], 'agentsStates': {'worker': {'status': 'completed'}}})
        self.assertEqual(chats.active_streams['a']['agents']['worker'], 'completed')
        self.assertNotIn('agents', chats.active_streams['b'])

    async def test_background_resume_and_completion_preserve_viewed_chat(self):
        self.state['active_thread_id'] = 'b'
        self.client.loaded_threads = set()
        self.context.bot.send_message = AsyncMock(return_value=MagicMock(message_id=99))
        self.context.bot.edit_message_text = AsyncMock()
        def finish(**kwargs):
            stream = chats.active_streams['a']
            stream.update(is_complete=True, result={'status': 'completed'}, final_message='Resultado A')
        self.client.start_turn.side_effect = finish
        with patch.object(chats, 'get_recent_sessions', return_value=[]), patch.object(chats, '_find_generated_images', return_value=[]):
            await chats.execute_turn(self.update, self.context, self.client, 'a', inputs=[{'type': 'text', 'text': 'Execute'}])
        self.assertEqual(self.state['active_thread_id'], 'b')
        self.assertTrue(self.state['active_chats']['a']['unread'])
        self.assertNotIn('a', chats.active_streams)
        self.client.resume_thread.assert_called_once_with('a')

    async def test_rejected_native_audio_is_preserved_for_retry(self):
        self.context.bot.send_message = AsyncMock(return_value=MagicMock(message_id=99))
        self.context.bot.edit_message_text = AsyncMock()
        self.client.start_turn.side_effect = RuntimeError('audio unsupported by selected model')
        items = [{'type': 'localAudio', 'path': 'C:/voice.ogg'}, {'type': 'text', 'text': 'Ouça'}]
        with patch.object(chats, 'get_recent_sessions', return_value=[]), patch.object(chats, '_find_generated_images', return_value=[]):
            await chats.execute_turn(self.update, self.context, self.client, 'a', inputs=items)
        draft = next(iter(self.state['drafts'].values()))
        self.assertEqual(draft['thread_id'], 'a')
        self.assertEqual(draft['parts'][0]['kind'], 'localAudio')
        self.assertNotIn('a', chats.active_streams)

    async def test_waiting_browser_login_does_not_block_turn_on_active_account(self):
        self.context.bot.send_message = AsyncMock(return_value=MagicMock(message_id=99))
        self.context.bot.edit_message_text = AsyncMock()
        def finish(**kwargs):
            chats.active_streams['a'].update(is_complete=True, result={'status': 'completed'}, final_message='Oi')
        self.client.start_turn.side_effect = finish
        with patch('bot.handlers.auth_handlers.account_manager', has_pending_login=True), patch.object(chats, 'get_recent_sessions', return_value=[]), patch.object(chats, '_find_generated_images', return_value=[]):
            await chats.execute_turn(self.update, self.context, self.client, 'a', prompt='oi')
        self.client.start_turn.assert_called_once()

    async def test_account_activation_preserves_draft_without_claiming_it_was_sent(self):
        await composer.stage_message(self.update, self.context, self.client, text='Não perder')
        did = next(iter(self.state['drafts']))
        self.update.callback_query.data = f'draft:send:{did}'
        with patch('bot.handlers.auth_handlers.account_change_in_progress', True), patch.object(chats, 'execute_turn', new_callable=AsyncMock) as execute:
            await composer.composer_callback(self.update, self.context, self.client)
        execute.assert_not_awaited()
        self.assertIn(did, self.state['drafts'])

    async def test_new_stream_messages_become_unread_until_opened(self):
        chats.register_stream_callbacks(self.client)
        chats.active_streams['a'] = {'text': '', 'is_complete': False}
        self.client.on_agent_message_delta('a', 'Nova mensagem')
        self.assertEqual(chats._conversation_status('a', {})[0], '⏳🔴')
        chats._mark_chat_read('a')
        self.assertEqual(chats._conversation_status('a', {})[0], '⏳')

    async def test_start_shows_brief_usage_at_end(self):
        self.update.callback_query = None
        with patch('bot.handlers.usage_handlers.brief_usage', new_callable=AsyncMock, return_value='⏱ 5h: 42% usado'), patch.object(chats.account_manager, 'get_active_account', return_value=None):
            await chats.start_command(self.update, self.context)
        self.assertTrue(self.update.message.reply_text.call_args.args[0].endswith('⏱ 5h: 42% usado'))

    async def test_every_chunk_of_codex_response_has_usage_footer(self):
        self.context.bot.send_message = AsyncMock(return_value=MagicMock(message_id=99))
        self.context.bot.edit_message_text = AsyncMock()
        def finish(**kwargs):
            chats.active_streams['a'].update(is_complete=True, result={'status': 'completed'}, final_message='x' * 7000)
        self.client.start_turn.side_effect = finish
        with patch('bot.handlers.usage_handlers.brief_usage', new_callable=AsyncMock, return_value='⏱ 5h: 42% usado') as brief, patch.object(chats, 'get_recent_sessions', return_value=[]), patch.object(chats, '_find_generated_images', return_value=[]):
            await chats.execute_turn(self.update, self.context, self.client, 'a', prompt='Execute')
        brief.assert_awaited_once_with(self.client)
        replies = [call.kwargs['text'] for call in self.context.bot.edit_message_text.call_args_list]
        replies += [call.kwargs['text'] for call in self.context.bot.send_message.call_args_list[1:]]
        self.assertEqual(len(replies), 3)
        for reply in replies:
            self.assertTrue(reply.endswith('⏱ 5h: 42% usado'))


if __name__ == '__main__':
    unittest.main()
