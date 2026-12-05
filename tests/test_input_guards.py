"""Verify input interruption using mocks; never dispatch operating-system input."""
from contextlib import ExitStack
import unittest
from unittest.mock import patch

import game_window as window


class InputGuards(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        self.key = stack.enter_context(patch.object(window, '_key'))
        self.mouse = stack.enter_context(patch.object(window, '_mouse'))
        stack.enter_context(patch.object(window, 'dpi_context', return_value=0))
        stack.enter_context(patch.object(window.time, 'sleep'))
        self.stop = stack.enter_context(patch.object(window, 'stop_pressed', return_value=False))
        self.focus = stack.enter_context(patch.object(window, 'is_foreground', return_value=True))
        self.clear = stack.enter_context(patch.object(window, '_uncovered', return_value=True))
        stack.enter_context(patch.object(window, '_client_bounds', return_value=(0, 0, 100, 100)))
        stack.enter_context(patch.object(window, '_in_client', return_value=True))

    def apply(self, stopped=lambda: False):
        window.apply_action(123, 0, 0, 0, (('W',),) * 6, stopped)

    def assert_no_input(self):
        self.key.assert_not_called()
        self.mouse.assert_not_called()

    def test_stopped_session_sends_nothing(self):
        with self.assertRaises(window.FrameUnavailable):
            self.apply(lambda: True)
        self.assert_no_input()

    def test_f8_sends_nothing(self):
        self.stop.return_value = True
        with self.assertRaises(window.FrameUnavailable):
            self.apply()
        self.assert_no_input()

    def test_focus_loss_sends_nothing(self):
        self.focus.return_value = False
        with self.assertRaises(window.FrameUnavailable):
            self.apply()
        self.assert_no_input()

    def test_covered_window_sends_nothing(self):
        self.clear.return_value = False
        with self.assertRaises(window.FrameUnavailable):
            self.apply()
        self.assert_no_input()

    def test_focus_loss_releases_held_key(self):
        self.focus.side_effect = [True, False]
        with self.assertRaises(window.FrameUnavailable) as caught:
            self.apply()
        self.assertTrue(caught.exception.possibly_sent)
        self.assertEqual(self.key.call_args_list, [unittest.mock.call('W', True), unittest.mock.call('W', False)])
        self.mouse.assert_not_called()

    def test_system_shortcuts_rejected_before_dispatch(self):
        for keys in [('Alt', 'F4'), ('Ctrl', 'Alt', 'Delete'), ('F8',), ('PrintScreen',)]:
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                window.apply_action(123, 0, 0, 0, (keys,) * 6, lambda: False)
        self.assert_no_input()


if __name__ == '__main__':
    unittest.main()
