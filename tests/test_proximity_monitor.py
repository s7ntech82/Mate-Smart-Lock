import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from gi.repository import GLib

from mate_smart_lock.core import proximity_monitor
from mate_smart_lock.ui.main_window import MainWindow


class ProximityMonitorTests(unittest.TestCase):
    def setUp(self):
        self.context = GLib.MainContext.default()
        self.idle_ids = []
        self.timer_ids = []
        self.addCleanup(self.remove_sources)

        idle_add = GLib.idle_add
        timeout_add_seconds = GLib.timeout_add_seconds

        def add_idle(callback):
            source_id = idle_add(callback)
            self.idle_ids.append(source_id)
            return source_id

        def add_timer(interval, callback):
            source_id = timeout_add_seconds(interval, callback)
            self.timer_ids.append(source_id)
            return source_id

        idle_registration = patch.object(GLib, "idle_add", side_effect=add_idle)
        idle_registration.start()
        self.addCleanup(idle_registration.stop)
        timer_registration = patch.object(GLib, "timeout_add_seconds", side_effect=add_timer)
        self.schedule_timer = timer_registration.start()
        self.addCleanup(timer_registration.stop)

        self.values = {"polling_interval": 5}
        self.config = SimpleNamespace(get=self.values.get, set=self.values.__setitem__)
        self.session = Mock()
        self.monitor = proximity_monitor.ProximityMonitor(self.config, self.session)
        self.addCleanup(self.monitor.stop)
        self.state_changed = Mock()
        self.monitor.on_state_changed = self.state_changed

    def active_sources(self, source_ids):
        return [source_id for source_id in source_ids if self.context.find_source_by_id(source_id)]

    def remove_sources(self):
        for source_id in self.active_sources(self.idle_ids + self.timer_ids):
            self.context.find_source_by_id(source_id).destroy()

    def tick(self):
        timer_id, = self.active_sources(self.timer_ids)
        self.context.find_source_by_id(timer_id).set_ready_time(0)
        self.assertTrue(self.context.iteration(False))

    def test_initial_check_runs_once_then_the_periodic_timer_takes_over(self):
        self.monitor.start()
        self.monitor.start()
        self.assertEqual(len(self.active_sources(self.timer_ids)), 1)
        self.assertEqual(self.schedule_timer.call_args.args[0], 5)
        self.assertTrue(self.context.iteration(False))
        self.state_changed.assert_called_once_with(False)
        self.assertEqual(self.active_sources(self.idle_ids), [])
        self.tick()
        self.tick()
        self.assertEqual(self.state_changed.call_count, 3)

    def test_gui_interval_change_replaces_the_timer_immediately(self):
        window = SimpleNamespace(app=SimpleNamespace(config=self.config, proximity_monitor=self.monitor))
        spin = Mock()
        self.monitor.start()
        self.assertTrue(self.context.iteration(False))

        for interval in (2, 60):
            with self.subTest(interval=interval):
                old_timer, = self.active_sources(self.timer_ids)
                spin.get_value.return_value = interval
                MainWindow._on_spin_changed(window, spin, "polling_interval")
                self.assertEqual(self.values["polling_interval"], interval)
                self.assertEqual(self.schedule_timer.call_args.args[0], interval)
                self.assertIsNone(self.context.find_source_by_id(old_timer))
                self.assertEqual(len(self.active_sources(self.timer_ids)), 1)

        current_timer, = self.active_sources(self.timer_ids)
        MainWindow._on_spin_changed(window, spin, "polling_interval")
        spin.get_value.return_value = 3
        MainWindow._on_spin_changed(window, spin, "debounce_limit")
        self.assertEqual(self.active_sources(self.timer_ids), [current_timer])
        self.state_changed.assert_called_once_with(False)

    def test_stop_cancels_the_pending_initial_check_and_timer(self):
        self.monitor.start()
        self.monitor.stop()
        self.assertEqual(self.active_sources(self.idle_ids + self.timer_ids), [])
        self.state_changed.assert_not_called()

    def test_restart_replaces_the_pending_initial_check_and_timer(self):
        self.monitor.start()
        old_ids = self.idle_ids + self.timer_ids
        self.monitor.restart()
        self.assertEqual(self.active_sources(old_ids), [])
        self.assertEqual(len(self.active_sources(self.timer_ids)), 1)
        self.assertTrue(self.context.iteration(False))
        self.state_changed.assert_called_once_with(False)
        self.assertEqual(self.active_sources(self.idle_ids), [])

    def test_automatic_actions_respect_device_debounce_and_opt_ins(self):
        cases = (
            (False, True, True),
            (True, False, False),
            (True, False, True),
            (True, True, False),
            (True, True, True),
        )
        for has_device, auto_lock, auto_unlock in cases:
            with self.subTest(has_device=has_device, auto_lock=auto_lock, auto_unlock=auto_unlock):
                self.values.update(
                    target_device_mac="00:00:00:00:00:00" if has_device else "",
                    debounce_limit=2,
                    auto_lock_enabled=auto_lock,
                    auto_unlock_enabled=auto_unlock,
                )
                self.session.reset_mock()
                monitor = proximity_monitor.ProximityMonitor(self.config, self.session)
                connection = patch.object(
                    proximity_monitor.BluetoothManager,
                    "is_device_connected",
                    side_effect=[False, True, False, False, True],
                )
                with connection as bluez, patch.object(proximity_monitor, "threading") as worker:
                    worker.Thread.side_effect = lambda *, target, daemon: SimpleNamespace(start=target)
                    monitor.start()
                    try:
                        self.assertTrue(self.context.iteration(False))
                        self.assertEqual(self.active_sources(self.idle_ids), [])
                        self.session.lock.assert_not_called()
                        self.tick()  # Reconnection resets the first missed check.
                        self.tick()
                        self.session.lock.assert_not_called()
                        self.tick()
                        self.assertEqual(self.session.lock.call_count, int(has_device and auto_lock))
                        self.session.unlock.assert_not_called()
                        self.tick()
                        expected_unlocks = int(has_device and auto_lock and auto_unlock)
                        self.assertEqual(self.session.unlock.call_count, expected_unlocks)
                        self.assertEqual(bluez.call_count, 5 if has_device else 0)
                    finally:
                        monitor.stop()
                        self.remove_sources()


if __name__ == "__main__":
    unittest.main()
