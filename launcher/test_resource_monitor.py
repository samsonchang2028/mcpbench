import unittest

from launcher import resource_monitor as rm

G = rm.GiB


class Clock:
    def __init__(self):
        self.t = 100.0

    def monotonic(self):
        return self.t

    def wall(self):
        return f'w{self.t:.1f}'

    def sleep(self, s):
        self.t += s


class Script:
    """Samples come from a list (or a function of time); the child exits after `runs` polls."""

    def __init__(self, clock, rows, runs, *, stop_on_signal=True):
        self.clock, self.rows, self.runs, self.polls = clock, rows, runs, 0
        self.taken, self.signals, self.stop_on_signal = 0, [], stop_on_signal

    def sample(self):
        if callable(self.rows):
            ram, swap = self.rows(self.clock.t)
        else:
            ram, swap = self.rows[min(self.taken, len(self.rows) - 1)]
        self.taken += 1
        return dict(monotonic=self.clock.t, wall_utc=self.clock.wall(), available_ram_bytes=ram,
                    pswpin=swap, pswpout=0)

    def poll(self):
        self.polls += 1
        if self.signals and self.stop_on_signal:
            return -9
        return 0 if self.polls > self.runs else None

    def interrupt(self):
        self.signals.append(self.clock.t)
        return 'delivered'


def supervisor(clock, script, **kw):
    kw.setdefault('owned_oom', lambda: False)
    kw.setdefault('baseline', lambda: [])
    return rm.Supervisor(sample=script.sample, sleep=clock.sleep, monotonic=clock.monotonic,
                         wall=clock.wall, **kw)


class SupervisorTest(unittest.TestCase):
    def test_clean_run_records_exit_without_trigger(self):
        c = Clock()
        s = Script(c, [(30 * G, 5)], runs=4)
        r = supervisor(c, s).run(s.poll, s.interrupt, reference=[])
        self.assertIsNone(r['trigger'])
        self.assertIsNone(r['signal_record'])
        self.assertFalse(r['interrupted'])
        self.assertEqual(r['exit']['returncode'], 0)
        self.assertEqual(r['supervision_ended'], 'child_exited')
        self.assertEqual(len(r['samples']), 5)

    def test_repolls_after_every_sleep(self):
        c = Clock()
        s = Script(c, [(30 * G, 0)], runs=3)
        r = supervisor(c, s).run(s.poll, s.interrupt, reference=[])
        self.assertEqual([x['monotonic'] for x in r['samples']], [100.0, 102.0, 104.0, 106.0])

    def test_continuous_swap_over_time_signals(self):
        # Swap grows with wall time, so a zero-length pre-signal interval shows no
        # change; the detected condition must still be acted on.
        c = Clock()
        s = Script(c, lambda t: (30 * G, int(t * 10)), runs=100)
        r = supervisor(c, s).run(s.poll, s.interrupt, reference=[])
        self.assertEqual(r['trigger']['condition'], 'swap_sustained')
        self.assertEqual(r['trigger']['detected_monotonic'], 106.0)
        self.assertEqual(len(s.signals), 1)
        self.assertTrue(r['interrupted'])
        self.assertLessEqual(r['pre_signal_sample']['monotonic'], r['signal_record']['sent_monotonic'])

    def test_swap_needs_exactly_three_active_intervals(self):
        c = Clock()
        two = [(30 * G, 0), (30 * G, 1), (30 * G, 2), (30 * G, 2), (30 * G, 3), (30 * G, 4), (30 * G, 4)]
        s = Script(c, two, runs=6)
        self.assertIsNone(supervisor(c, s).run(s.poll, s.interrupt, reference=[])['trigger'])
        c = Clock()
        three = [(30 * G, 0), (30 * G, 1), (30 * G, 2), (30 * G, 3), (30 * G, 3)]
        s = Script(c, three, runs=100)
        r = supervisor(c, s).run(s.poll, s.interrupt, reference=[])
        self.assertEqual(r['trigger']['condition'], 'swap_sustained')
        self.assertEqual(r['trigger']['detected_monotonic'], 106.0)

    def test_three_low_ram_samples_abort_even_if_ram_recovers(self):
        c = Clock()
        rows = [(30 * G, 0), (7 * G, 0), (7 * G, 0), (7 * G, 0), (30 * G, 0), (30 * G, 0)]
        s = Script(c, rows, runs=100)
        r = supervisor(c, s).run(s.poll, s.interrupt, reference=[])
        self.assertEqual(r['trigger']['condition'], 'ram_below_8gib')
        self.assertEqual(r['trigger']['detected_monotonic'], 106.0)
        self.assertEqual(r['pre_signal_sample']['available_ram_bytes'], 30 * G)
        self.assertEqual(len(s.signals), 1)

    def test_ram_boundary_and_two_low_samples(self):
        c = Clock()
        rows = [(8 * G, 0)] * 5 + [(7 * G, 0), (7 * G, 0), (30 * G, 0)] + [(30 * G, 0)] * 3
        s = Script(c, rows, runs=10)
        r = supervisor(c, s).run(s.poll, s.interrupt, reference=[])
        self.assertIsNone(r['trigger'])

    def test_exit_before_signal_is_detected_not_interrupted(self):
        c = Clock()
        s = Script(c, [(7 * G, 0)], runs=100)
        original = s.poll

        def poll():
            # The child exits after detection and the pre-signal sample.
            return 0 if s.taken >= 4 else original()
        r = supervisor(c, s).run(poll, s.interrupt, reference=[])
        self.assertEqual(r['trigger']['condition'], 'ram_below_8gib')
        self.assertEqual(r['signal_record'], dict(attempted=False, reason='exited_before_signal'))
        self.assertFalse(r['interrupted'])
        self.assertEqual(s.signals, [])
        self.assertEqual(r['exit']['returncode'], 0)

    def test_no_observation_between_final_poll_and_signal(self):
        c = Clock()
        s = Script(c, [(7 * G, 0)], runs=100)
        events = []
        baseline_calls = []

        def poll():
            events.append('poll')
            return s.poll()

        def interrupt():
            events.append('signal')
            return s.interrupt()

        def baseline():
            baseline_calls.append(1)
            events.append('observe')
            return []
        supervisor(c, s, baseline=baseline).run(poll, interrupt, reference=[])
        i = events.index('signal')
        self.assertEqual(events[i - 1], 'poll')

    def test_failed_signal_retries_then_reports_unsupervised(self):
        c = Clock()
        s = Script(c, [(7 * G, 0)], runs=10 ** 9)

        def broken():
            raise OSError('gone')
        r = supervisor(c, s).run(s.poll, broken, reference=[])
        self.assertEqual([x['outcome'] for x in r['signals']], ['failed:OSError'] * 2)
        self.assertFalse(r['signal_delivered'])
        self.assertFalse(r['interrupted'])
        self.assertIsNone(r['exit'])
        self.assertEqual(r['supervision_ended'], 'child_not_exited_after_signals')

    def test_exit_zero_after_signal_is_not_an_interruption(self):
        c = Clock()
        s = Script(c, [(7 * G, 0)], runs=100)
        s.interrupt = lambda: (s.signals.append(c.t), 'delivered')[1]
        s.stop_on_signal = False
        s.runs = 5
        r = supervisor(c, s).run(s.poll, s.interrupt, reference=[])
        self.assertTrue(r['signal_delivered'])
        self.assertFalse(r['interrupted'])

    def test_owned_oom_and_service_regression(self):
        c = Clock()
        s = Script(c, [(30 * G, 0)], runs=100)
        r = supervisor(c, s, owned_oom=lambda: True).run(s.poll, s.interrupt, reference=[])
        self.assertEqual(r['trigger']['condition'], 'owned_oom')
        c2 = Clock()
        s2 = Script(c2, [(30 * G, 0)], runs=100)
        before = [dict(cid='a', status='running', oom_killed=False, health='healthy', restarts=0)]
        after = [dict(cid='a', status='exited', oom_killed=False, health=None, restarts=0)]
        r2 = supervisor(c2, s2, baseline=lambda: after).run(s2.poll, s2.interrupt, reference=before)
        self.assertEqual(r2['trigger']['condition'], 'service_regression')

    def test_abort_rules_are_required_arguments(self):
        with self.assertRaises(TypeError):
            rm.Supervisor()
        c = Clock()
        s = Script(c, [(30 * G, 0)], runs=1)
        with self.assertRaises(TypeError):
            supervisor(c, s).run(s.poll, s.interrupt)

    def test_persistent_observation_failure_stops_run_with_record(self):
        c = Clock()
        s = Script(c, [(30 * G, 0)], runs=100)

        def broken():
            raise ValueError('baseline_unobservable')
        r = supervisor(c, s, baseline=broken).run(s.poll, s.interrupt, reference=[])
        self.assertEqual(r['trigger']['condition'], 'monitor_unavailable')
        self.assertTrue(r['interrupted'])

    def test_single_transient_failure_is_retried(self):
        c = Clock()
        s = Script(c, [(30 * G, 0)], runs=4)
        calls = []

        def flaky():
            calls.append(1)
            if len(calls) == 1:
                raise ValueError('race')
            return []
        r = supervisor(c, s, baseline=flaky).run(s.poll, s.interrupt, reference=[])
        self.assertIsNone(r['trigger'])
        self.assertEqual(r['exit']['returncode'], 0)


class RegressionTest(unittest.TestCase):
    def row(self, **kw):
        return dict(dict(cid='a', status='running', oom_killed=False, health=None, restarts=0), **kw)

    def test_regression_kinds(self):
        r = self.row
        self.assertEqual(rm.regressions([r()], [r()]), [])
        self.assertEqual(rm.regressions([r()], []), ['a'])
        self.assertEqual(rm.regressions([r()], [r(status='exited')]), ['a'])
        self.assertEqual(rm.regressions([r()], [r(oom_killed=True)]), ['a'])
        self.assertEqual(rm.regressions([r(health='healthy')], [r(health='unhealthy')]), ['a'])
        self.assertEqual(rm.regressions([r(health='starting')], [r(health='unhealthy')]), ['a'])
        self.assertEqual(rm.regressions([r()], [r(restarts=1)]), ['a'])
        self.assertEqual(rm.regressions([r(health='unhealthy')], [r(health='unhealthy')]), [])


class Proc:
    def __init__(self, stdout='', stderr='', returncode=0):
        self.stdout, self.stderr, self.returncode = stdout, stderr, returncode


class BaselineTest(unittest.TestCase):
    STATE = '0 {"Status":"running","OOMKilled":false}'

    def fake(self, inspect):
        def run(args, **kw):
            return Proc('a\nb\n') if args[1] == 'ps' else inspect
        return run

    def test_rows_include_restart_count(self):
        run = self.fake(Proc('a 3 {"Status":"running","OOMKilled":false}\nb ' + self.STATE + '\n'))
        rows = rm.container_baseline(run)
        self.assertEqual([(r['cid'], r['restarts']) for r in rows], [('a', 3), ('b', 0)])

    def test_container_removed_between_ps_and_inspect_is_absent(self):
        run = self.fake(Proc('a ' + self.STATE + '\n', 'Error: No such object: b\n', 1))
        self.assertEqual([r['cid'] for r in rm.container_baseline(run)], ['a'])

    def test_other_inspect_failure_is_unobservable(self):
        for p in (Proc('a ' + self.STATE + '\n', 'permission denied\n', 1),
                  Proc('', 'Error: No such object: b\n', 1)):
            with self.assertRaises(ValueError):
                rm.container_baseline(self.fake(p))


class AdmissionTest(unittest.TestCase):
    def run_admission(self, rows, baselines=None, free=30 * G):
        c = Clock()
        s = Script(c, rows, runs=0)
        seq = iter(baselines or [[], []])
        disk = lambda p: type('D', (), {'free': free})()
        return rm.admission('test', ['/x'], sample=s.sample, baseline=lambda: next(seq),
                            sleep=c.sleep, disk=disk)

    def test_isolated_swap_passes_policy_but_not_strict(self):
        rows = [(30 * G, 0)] * 10 + [(30 * G, 3)] * 30
        d = self.run_admission(rows)
        self.assertTrue(d['passed'])
        self.assertFalse(d['checks']['swap_strict_zero'])
        self.assertEqual(d['checks']['swap_max_consecutive_intervals'], 1)
        self.assertEqual(d['checks']['duration_s'], 60.0)

    def test_swap_streak_boundary(self):
        two = [(30 * G, 0)] * 5 + [(30 * G, 1), (30 * G, 2)] + [(30 * G, 2)] * 30
        three = [(30 * G, 0)] * 5 + [(30 * G, 1), (30 * G, 2), (30 * G, 3)] + [(30 * G, 3)] * 30
        self.assertTrue(self.run_admission(two)['passed'])
        self.assertFalse(self.run_admission(three)['passed'])

    def test_threshold_boundaries(self):
        self.assertTrue(self.run_admission([(20 * G, 0)] * 40, free=20 * G)['passed'])
        self.assertFalse(self.run_admission([(20 * G - 1, 0)] * 40)['passed'])
        self.assertFalse(self.run_admission([(30 * G, 0)] * 40, free=20 * G - 1)['passed'])

    def test_sustained_swap_low_ram_disk_and_baseline_fail(self):
        self.assertFalse(self.run_admission([(30 * G, n) for n in range(40)])['passed'])
        self.assertFalse(self.run_admission([(19 * G, 0)] * 40)['passed'])
        self.assertFalse(self.run_admission([(30 * G, 0)] * 40, free=19 * G)['passed'])
        row = dict(cid='a', status='running', oom_killed=False, health='healthy', restarts=0)
        changed = dict(row, health='unhealthy')
        self.assertFalse(self.run_admission([(30 * G, 0)] * 40, baselines=[[row], [changed]])['passed'])


if __name__ == '__main__':
    unittest.main()
