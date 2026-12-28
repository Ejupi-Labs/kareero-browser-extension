"""Simulated X events and frame replies only. Never connect to a display."""
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import browser
import paint


def frame(stamp, epoch=123):
    return {'result': {'type': 'object', 'value': [epoch, stamp]}}


class Intervals(unittest.TestCase):
    def setUp(self):
        self.events = Mock()
        self.pipe = Mock(deadline=100)
        self.toolbar = SimpleNamespace(client=self.pipe, popup_session='action')
        self.pipe.request.side_effect = [frame(i) for i in range(60)]
        clock = patch.object(paint.time, 'monotonic', return_value=10)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    @contextmanager
    def watch(self, fences):
        self.events.fence.side_effect = fences
        with patch.object(paint, '_Client', return_value=self.events) as connection:
            try:
                with paint.observe(self.toolbar, 81) as damage:
                    yield damage
            finally:
                connection.assert_called_once_with(81)
                self.events.close.assert_called_once_with()

    def test_initial_exposure_does_not_count(self):
        with self.assertRaisesRegex(browser.BrowserFailure, '^paint-inactive$'), self.watch([True]+[False]*56+[True]) as d:
            d.activity(123)
        self.assertEqual(self.pipe.request.call_count, 55)
        self.assertEqual(self.events.fence.call_count, 57)

    def test_damage_during_reference_still_requires_three_full_intervals(self):
        self.pipe.deadline = 11
        with self.watch([True, True, True]+[False]*7) as damage:
            damage.activity(123)
            self.pipe.request.assert_not_called()
            self.assertEqual(self.events.fence.call_count, 2)
            damage.settle(123)
            self.assertEqual(self.pipe.request.call_count, 4)
            self.assertEqual(self.events.fence.call_count, 7)
            damage.before()
            self.assertEqual(self.pipe.request.call_count, 4)
            damage.between()
            self.assertEqual(self.pipe.request.call_count, 5)
            self.pipe.request.assert_called_with('Runtime.evaluate',
                {'expression': paint.FRAME, 'returnByValue': True, 'awaitPromise': True},
                session='action', absolute=11)
            damage.unchanged()
            self.assertEqual(self.events.fence.call_count, 10)

    def test_last_permitted_activity_leaves_five_callbacks(self):
        with self.watch([False]*56+[True]+[False]*8) as damage:
            damage.activity(123)
            self.assertEqual(self.pipe.request.call_count, 55)
            damage.settle(123)
            self.assertEqual(self.pipe.request.call_count, 59)
            damage.before()
            damage.between()
            damage.unchanged()
            self.assertEqual(self.pipe.request.call_count, 60)
            self.events.fence.assert_called_with(12)

    def test_an_interruption_restarts_the_three_intervals(self):
        with self.watch([False, True, False, True, False, False, True]+[False]*7) as damage:
            damage.activity(123)
            damage.settle(123)
            self.assertEqual(self.pipe.request.call_count, 8)
            self.events.fence.assert_called_with(12)
            damage.before()
            damage.between()
            damage.unchanged()

    def test_three_clean_callbacks_after_damage_are_only_two_intervals(self):
        with self.assertRaisesRegex(browser.BrowserFailure, '^paint-unstable$'), self.watch(
                [False, True, False]+[True, False, False, False]*15) as damage:
            damage.activity(123)
            damage.settle(123)
        self.assertEqual(self.pipe.request.call_count, 59)

    def test_busy_paint_cannot_extend_the_frame_budget(self):
        with self.assertRaisesRegex(browser.BrowserFailure, '^paint-unstable$'), self.watch([True]*62) as damage:
            damage.activity(123)
            damage.settle(123)
        self.assertEqual(self.pipe.request.call_count, 59)

    def test_damage_around_the_samples_is_terminal(self):
        for offset, label in enumerate(('before', 'between', 'after')):
            self.events.reset_mock()
            self.pipe.request.side_effect = [frame(i) for i in range(5)]
            with self.assertRaisesRegex(browser.BrowserFailure, '^paint-'+label+'$'), self.watch(
                    [False, True]+[False]*(5+offset)+[True]) as damage:
                damage.activity(123)
                damage.settle(123)
                damage.before()
                damage.between()
                damage.unchanged()
            self.assertEqual(self.events.fence.call_count, 8+offset)

    def test_missing_final_fence_is_not_success(self):
        with self.assertRaisesRegex(browser.BrowserFailure, '^paint-invalid$'), self.watch([False, True]+[False]*7) as damage:
            damage.activity(123)
            damage.settle(123)
            damage.before()
            damage.between()

    def test_pre_key_confirmation_rejects_late_changes_without_another_callback(self):
        for cause, reason in (('damage', 'confirm'), ('timeout', 'limit'), ('session', 'invalid')):
            self.events.reset_mock()
            self.pipe.request.reset_mock()
            self.clock.return_value = 10
            self.toolbar.popup_session = 'action'
            self.pipe.request.side_effect = [frame(n) for n in range(5)]
            with self.assertRaisesRegex(browser.BrowserFailure, '^paint-'+reason+'$'), self.watch(
                    [False, True]+[False]*9+[True]) as damage:
                damage.activity(123)
                damage.settle(123)
                damage.before()
                damage.between()
                damage.unchanged()
                damage.confirm()
                if cause == 'timeout':
                    self.clock.return_value = 12
                elif cause == 'session':
                    self.toolbar.popup_session = 'other'
                damage.confirm()
            self.assertEqual(self.pipe.request.call_count, 5)

    def test_stale_animation_frame_before_settling_or_between_samples(self):
        for stamps in ([1, 1], [1, 2, 3, 4, 5, 5]):
            self.events.reset_mock()
            self.pipe.request.side_effect = [frame(n) for n in stamps]
            with self.assertRaisesRegex(browser.BrowserFailure, '^paint-invalid$'), self.watch(
                    [False, False, True]+[False]*8) as d:
                d.activity(123)
                d.settle(123)
                d.before()
                d.between()
                d.unchanged()

    def test_original_session_and_epoch_and_order_are_required(self):
        for change in ('session', 'epoch', 'repeat', 'skip', 'last-session'):
            self.events.reset_mock()
            self.toolbar.popup_session = 'action'
            with self.assertRaisesRegex(browser.BrowserFailure, '^paint-invalid$'), self.watch(
                    [False, True]+[False]*8) as d:
                d.activity(123)
                if change == 'repeat':
                    d.activity(123)
                if change == 'session':
                    self.toolbar.popup_session = 'other'
                d.settle(124 if change == 'epoch' else 123)
                if change != 'skip':
                    d.before()
                d.between()
                if change == 'last-session':
                    self.toolbar.popup_session = 'other'
                d.unchanged()

    def test_bad_frame_epoch_or_repeated_timestamp(self):
        for reply in (None, {}, frame(1, 124), frame(0), frame(True), frame(float('nan')),
                      dict(frame(1), exceptionDetails={}), {'result': {'type': 'object', 'value': None}}):
            self.events.reset_mock()
            self.pipe.request.side_effect = [frame(0), reply]
            with self.assertRaisesRegex(browser.BrowserFailure, '^paint-invalid$'), self.watch([False, True, False, False]) as d:
                d.activity(123)
                d.settle(123)

    def test_late_frame_is_never_counted(self):
        def late(*args, **kwargs):
            self.clock.return_value = 12
            return frame(1)
        self.pipe.request.side_effect = late
        with self.assertRaisesRegex(browser.BrowserFailure, '^paint-limit$'), self.watch([False, True, False]) as damage:
            damage.activity(123)
            damage.settle(123)
        self.assertEqual(self.pipe.request.call_count, 1)

    def test_body_failure_releases_subscription_without_another_read(self):
        with self.assertRaisesRegex(browser.BrowserFailure, '^native-unowned$'), self.watch([True]):
            raise browser.BrowserFailure('native-unowned')
        self.events.fence.assert_called_once_with(12)
        self.pipe.request.assert_not_called()


class Events(unittest.TestCase):
    def setUp(self):
        self.source = object.__new__(paint._Client)
        source = self.source
        source.display, source.handle, source.client, source.kind = 10, 11, 81, 92
        source.error, source.geometry, source.remaining = False, None, 2048
        source.x, source.damage, source._guard = Mock(), Mock(), nullcontext
        source.x.XSync.return_value = 1
        source.x.XCloseDisplay.return_value = 0

    def event(self):
        return paint._Notify(92, 3, 0, 10, 81, 11, 0, 0, 30,
                             paint._Rect(0, 0, 5, 9), paint._Rect(8, 24, 960, 800))

    def test_only_real_raw_events_for_this_client_and_resource(self):
        self.source._validate(self.event())
        for field, value in (('type', 93), ('send_event', 1), ('display', 1), ('drawable', 82),
                             ('damage', 12), ('level', 1), ('more', 3),
                             ('area', paint._Rect(0, 0, 0, 8)), ('area', paint._Rect(959, 0, 2, 1))):
            event = self.event()
            setattr(event, field, value)
            with self.assertRaisesRegex(browser.BrowserFailure, '^paint-invalid$'):
                self.source._validate(event)
        event = self.event()
        event.geometry.y += 1
        with self.assertRaisesRegex(browser.BrowserFailure, '^paint-geometry$'):
            self.source._validate(event)

    def test_fence_rejects_excessive_events_or_failed_sync(self):
        self.source.x.XPending.return_value = 2049
        with self.assertRaisesRegex(browser.BrowserFailure, '^paint-limit$'):
            self.source.fence(paint.time.monotonic()+2)
        self.source.x.XNextEvent.assert_not_called()
        self.source.x.XSync.return_value = 0
        with self.assertRaisesRegex(browser.BrowserFailure, '^paint-invalid$'):
            self.source.fence(paint.time.monotonic()+2)

    def test_fence_consumes_a_complete_batch_and_requires_the_last_rectangle(self):
        events = iter((1, 0, 1))
        def deliver(display, pointer):
            self.assertEqual(display, 10)
            event = self.event()
            event.more = next(events)
            paint.c.cast(pointer, paint.c.POINTER(paint._Event)).contents.notice = event
            return 0
        self.source.x.XNextEvent.side_effect = deliver
        self.source.x.XPending.side_effect = [2, 1, 0, 0, 1, 0]
        deadline = paint.time.monotonic()+2
        self.assertTrue(self.source.fence(deadline))
        self.assertFalse(self.source.fence(deadline))
        with self.assertRaisesRegex(browser.BrowserFailure, '^paint-invalid$'):
            self.source.fence(deadline)
        self.assertEqual(self.source.remaining, paint.MAX_EVENTS-3)
        self.assertEqual(self.source.x.XSync.call_count, 3)

    def test_destroy_and_close_even_on_server_error(self):
        self.source.error = True
        with self.assertRaisesRegex(browser.BrowserFailure, '^paint-close$'):
            self.source.close()
        self.source.close()
        self.source.damage.XDamageDestroy.assert_called_once_with(10, 11)
        self.source.x.XCloseDisplay.assert_called_once_with(10)

    def test_no_extension_or_failed_subscription(self):
        for available in (False, True):
            self.setUp()
            self.source.display = self.source.handle = None
            self.source.x.XOpenDisplay.return_value = 10
            self.source.damage.XDamageQueryExtension.return_value = 0
            if available:
                self.source.damage.XDamageQueryExtension.side_effect = OSError()
            with patch.object(paint, '_Client', return_value=self.source), self.assertRaisesRegex(
                    browser.BrowserFailure, '^paint-support$'):
                with paint.observe(None, 81):
                    self.fail('unexpected observation')
            self.source.x.XCloseDisplay.assert_called_once_with(10)


if __name__ == '__main__':
    unittest.main()
