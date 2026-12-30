"""Consent contract using only synthetic verifier and window results, including on Windows."""
import importlib.util
from pathlib import Path
from threading import Event
import time
import unittest
from unittest.mock import patch


PATH = Path(__file__).resolve().parents[1] / 'skills/omni-bi-engineer/scripts/windows_draft_consent.py'
spec = importlib.util.spec_from_file_location('draft_consent_test', PATH)
consent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(consent)


class Consent(unittest.TestCase):
    def setUp(self):
        self.system = self.enterContext(patch.object(consent, '_supported', return_value=True))
        self.active = self.enterContext(patch.object(consent, '_active', return_value=True))
        self.verifier = self.enterContext(patch.object(consent, '_verify', return_value=True))
        self.message = 'Review the summary draft\nVersion 3'
        self.deadline = time.monotonic() + 5

    def test_never_prompt_on_unsupported_or_noninteractive_system(self):
        self.system.return_value = False
        self.assertFalse(consent.confirm(self.message))
        self.active.assert_not_called()
        self.system.return_value = True
        self.active.return_value = False
        self.assertFalse(consent.confirm(self.message))
        self.verifier.assert_not_called()

    def test_bad_messages_timeout_and_concurrent_attempts_do_not_prompt(self):
        for message in ('', '   ', None, 'a' * 513, 'name\0extra', 'review\u202edetails'):
            self.assertFalse(consent.confirm(message))
        for timeout in (0, -1, 121, True, 1.2):
            self.assertFalse(consent.confirm(self.message, timeout=timeout))
        with consent._LOCK:
            self.assertFalse(consent.confirm(self.message))
        self.verifier.assert_not_called()

    def test_only_current_verification_is_accepted(self):
        self.verifier.side_effect = [True, False, 1, OSError(), KeyboardInterrupt(), True]
        for expected in (True, False, False, False, False, True):
            self.assertIs(consent.confirm(self.message), expected)
        self.assertEqual(self.verifier.call_count, 6)

    def result(self, status, value, *, present=True, error=0, interrupted=False):
        history = self.history = []

        def method(pointer, index, *args):
            def call(obj, *out):
                history.append((pointer, index))
                if index in (7, 8):
                    out[0]._obj.value = status if index == 7 else value
                return error if index == 8 else 0
            return call

        stop = Event()
        if interrupted:
            stop.set()
        with patch.object(consent, '_method', side_effect=method):
            return consent._wait('info', 'operation', lambda: present, self.deadline, stop)

    def test_only_completed_and_verified_return_true(self):
        for value in (-1, 1, 2, 3, 4, 5, 6, 7):
            self.assertFalse(self.result(1, value))
        self.assertTrue(self.result(1, 0))
        self.assertEqual(self.history, [('info', 7), ('operation', 8), ('info', 10)])
        self.active.return_value = False
        self.assertFalse(self.result(1, 0))

    def test_abort_on_window_loss_deadline_or_interruption(self):
        self.assertFalse(self.result(1, 0, present=False))
        self.assertEqual(self.history, [('info', 9)])
        self.assertFalse(self.result(1, 0, interrupted=True))
        self.assertEqual(self.history, [('info', 9)])
        self.deadline = time.monotonic() - 1
        self.assertFalse(self.result(1, 0))
        self.assertEqual(self.history, [('info', 9)])

    def test_never_take_result_after_cancellation_or_failure(self):
        for status in (-1, 2, 3):
            self.assertFalse(self.result(status, 0))
            self.assertNotIn(('operation', 8), self.history)
        with self.assertRaises(OSError):
            self.result(1, 0, error=-1)
        self.assertEqual(self.history[-1], ('info', 10))


if __name__ == '__main__':
    unittest.main()
