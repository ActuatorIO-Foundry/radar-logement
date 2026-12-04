import threading
import unittest
from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from radar.scheduler import Schedule, interval_hours, scheduled_searches
from radar.seed import default_settings
from radar.store import AlreadyRunning, Store


class ScheduleTests(unittest.TestCase):
    now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc).timestamp()

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(directory.name, [], default_settings())
        self.clock = Mock(return_value=self.now)
        self.start = Mock(wraps=self.store.create_run)
        self.schedule = Schedule(self.store, self.start, 6, self.clock)

    def configure(self):
        self.store.update_settings({'communes': ['Rennes']})

    def completed(self, start, end):
        self.configure()
        item = self.store.create_run()
        self.store.update_run(item['id'], lambda row: row.update(
            status='completed', startedAt=start, finishedAt=end))

    def test_explicit_interval_and_disabled_default(self):
        for value in (None, '', '  '):
            self.assertIsNone(interval_hours(value))
        for value in ('0', '-1', '1.5', '169', 'abc'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                interval_hours(value)
        self.assertEqual(interval_hours('1'), 1)
        self.assertEqual(interval_hours(' 168 '), 168)

    def test_first_configured_profile_and_active_run(self):
        self.schedule.check()
        self.start.assert_not_called()
        self.configure()
        self.schedule.check()
        self.assertEqual(len(self.store.runs()), 1)
        self.clock.return_value += 6 * 3600
        self.schedule.check()
        self.start.assert_called_once()

    def test_recent_manual_completion_delays_until_exact_deadline(self):
        self.completed('2026-12-03T04:30:00Z', '2026-12-04T10:30:00+01:00')
        self.assertEqual(self.schedule.check(), 3.5 * 3600)
        self.start.assert_not_called()
        self.clock.return_value += 3.5 * 3600
        self.schedule.check()
        self.start.assert_called_once()

    def test_start_date_fallback_and_missed_intervals_coalesce(self):
        self.completed('2026-12-04T11:00:00Z', None)
        self.assertEqual(self.schedule.check(), 5 * 3600)
        self.clock.return_value += 4 * 86400
        self.schedule.check()
        self.schedule.check()
        self.start.assert_called_once()

    def test_failed_launch_waits_for_interval(self):
        self.configure()
        self.start.side_effect = RuntimeError('busy')
        with self.assertLogs('logement-radar', 'ERROR'):
            self.assertEqual(self.schedule.check(), 6 * 3600)
        self.clock.return_value += 100
        self.assertEqual(self.schedule.check(), 6 * 3600 - 100)
        self.start.assert_called_once()

    def test_manual_launch_winning_race_is_accepted(self):
        self.configure()
        self.start.side_effect = AlreadyRunning({'id': 'just-started'})
        self.assertGreater(self.schedule.check(), 0)
        self.start.assert_called_once()

    def test_disabled_scheduler_never_spawns_thread(self):
        with patch.object(threading, 'Thread', side_effect=AssertionError), scheduled_searches(self.store, self.start, None):
            pass
        self.start.assert_not_called()

    def test_enabled_scheduler_stops_when_context_closes(self):
        self.configure()
        called = threading.Event()
        with scheduled_searches(self.store, called.set, 1):
            self.assertTrue(called.wait(3))
        self.assertFalse(any(t.name == 'radar-scheduler' for t in threading.enumerate()))
