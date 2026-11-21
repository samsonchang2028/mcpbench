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
    """Samples come from a list; the child exits after `runs` polls."""

    def __init__(self, clock, rows, runs, exit_on_repoll=False):
        self.clock, self.rows, self.runs, self.polls = clock, list(rows), runs, 0
        self.exit_on_repoll, self.taken, self.signals = exit_on_repoll, 0, []

    def sample(self):
        ram, swap = self.rows[min(self.taken, len(self.rows) - 1)]
        self.taken += 1
        return dict(monotonic=self.clock.t, wall_utc=self.clock.wall(), available_ram_bytes=ram,
                    pswpin=swap, pswpout=0)

    def poll(self):
        self.polls += 1
        if self.signals:
            return -9
        return 0 if self.polls > self.runs else None

    def interrupt(self):
        self.signals.append(self.clock.t)
        return 'delivered'


def supervisor(clock, script, **kw):
    return rm.Supervisor(sample=script.sample, baseline=lambda: [], sleep=clock.sleep,
                         monotonic=clock.monotonic, wall=clock.wall, **kw)


class SupervisorTest(unittest.TestCase):
    def test_clean_run_records_exit_without_trigger(self):
        c = Clock()
        s = Script(c, [(30 * G, 5)], runs=4)
        r = supervisor(c, s).run(s.poll, s.interrupt)
        self.assertIsNone(r['trigger'])
        self.assertIsNone(r['signal_record'])
        self.assertFalse(r['interrupted'])
        self.assertEqual(r['exit']['returncode'], 0)
        self.assertEqual(len(r['samples']), 5)

    def test_repolls_after_every_sleep(self):
        c = Clock()
        s = Script(c, [(30 * G, 0)], runs=3)
        r = supervisor(c, s).run(s.poll, s.interrupt)
        times = [x['monotonic'] for x in r['samples']]
        self.assertEqual(times, [100.0, 102.0, 104.0, 106.0])

    def test_sustained_swap_signals_after_fresh_repoll(self):
        c = Clock()
        s = Script(c, [(30 * G, n) for n in range(10)], runs=100)
        r = supervisor(c, s).run(s.poll, s.interrupt)
        self.assertEqual(r['trigger']['condition'], 'swap_sustained')
        self.assertIsNotNone(r['pre_signal_sample'])
        self.assertTrue(r['signal_record']['attempted'])
        self.assertEqual(r['signal_record']['outcome'], 'delivered')
        self.assertTrue(r['interrupted'])
        self.assertEqual(r['exit']['returncode'], -9)
        self.assertLessEqual(r['pre_signal_sample']['monotonic'], r['signal_record']['sent_monotonic'])

    def test_transient_swap_does_not_trigger(self):
        c = Clock()
        rows = [(30 * G, 0), (30 * G, 3), (30 * G, 3), (30 * G, 3), (30 * G, 4), (30 * G, 4)]
        s = Script(c, rows, runs=5)
        r = supervisor(c, s).run(s.poll, s.interrupt)
        self.assertIsNone(r['trigger'])
        self.assertEqual(s.signals, [])

    def test_ram_needs_three_low_samples(self):
        c = Clock()
        rows = [(30 * G, 0), (7 * G, 0), (7 * G, 0), (30 * G, 0), (7 * G, 0), (7 * G, 0), (7 * G, 0), (7 * G, 0)]
        s = Script(c, rows, runs=100)
        r = supervisor(c, s).run(s.poll, s.interrupt)
        self.assertEqual(r['trigger']['condition'], 'ram_below_8gib')
        self.assertEqual(r['trigger']['detected_monotonic'], 112.0)

    def test_exit_before_signal_is_detected_not_interrupted(self):
        c = Clock()
        s = Script(c, [(7 * G, 0)], runs=100)
        sup = supervisor(c, s)
        original = s.poll

        def poll():
            # The child exits between detection and the pre-signal re-poll.
            return 0 if s.taken >= 4 else original()
        r = sup.run(poll, s.interrupt)
        self.assertEqual(r['trigger']['condition'], 'ram_below_8gib')
        self.assertEqual(r['signal_record'], dict(attempted=False, reason='exited_before_signal'))
        self.assertFalse(r['interrupted'])
        self.assertEqual(s.signals, [])
        self.assertEqual(r['exit']['returncode'], 0)

    def test_condition_cleared_on_repoll_does_not_signal(self):
        c = Clock()
        rows = [(30 * G, 0), (7 * G, 0), (7 * G, 0), (7 * G, 0), (30 * G, 0), (30 * G, 0)]
        s = Script(c, rows, runs=6)
        r = supervisor(c, s).run(s.poll, s.interrupt)
        self.assertEqual(s.signals, [])
        self.assertIsNone(r['signal_record'])
        self.assertEqual(r['exit']['returncode'], 0)

    def test_failed_signal_is_not_an_interruption(self):
        c = Clock()
        s = Script(c, [(7 * G, 0)], runs=100)

        def broken():
            raise OSError('gone')
        r = supervisor(c, s).run(lambda: None if c.t < 200 else 1, broken)
        self.assertEqual(r['signal_record']['outcome'], 'failed:OSError')
        self.assertFalse(r['interrupted'])

    def test_owned_oom_and_service_regression(self):
        c = Clock()
        s = Script(c, [(30 * G, 0)], runs=100)
        r = supervisor(c, s, owned_oom=lambda: True).run(s.poll, s.interrupt)
        self.assertEqual(r['trigger']['condition'], 'owned_oom')
        c2 = Clock()
        s2 = Script(c2, [(30 * G, 0)], runs=100)
        before = [dict(cid='a', status='running', oom_killed=False, health='healthy')]
        sup = rm.Supervisor(sample=s2.sample, sleep=c2.sleep, monotonic=c2.monotonic, wall=c2.wall,
                            baseline=lambda: [dict(cid='a', status='exited', oom_killed=False, health=None)])
        r2 = sup.run(s2.poll, s2.interrupt, reference=before)
        self.assertEqual(r2['trigger']['condition'], 'service_regression')


class Proc:
    def __init__(self, stdout='', stderr='', returncode=0):
        self.stdout, self.stderr, self.returncode = stdout, stderr, returncode


class BaselineTest(unittest.TestCase):
    STATE = '{"Status":"running","OOMKilled":false}'

    def fake(self, inspect):
        def run(args, **kw):
            return Proc('a\nb\n') if args[1] == 'ps' else inspect
        return run

    def test_container_removed_between_ps_and_inspect_is_absent(self):
        run = self.fake(Proc('a ' + self.STATE + '\n', 'Error: No such object: b\n', 1))
        self.assertEqual([r['cid'] for r in rm.container_baseline(run)], ['a'])

    def test_other_inspect_failure_is_unobservable(self):
        for p in (Proc('a ' + self.STATE + '\n', 'permission denied\n', 1),
                  Proc('', 'Error: No such object: b\n', 1)):
            with self.assertRaises(ValueError):
                rm.container_baseline(self.fake(p))

    def test_persistent_observation_failure_stops_run_with_record(self):
        c = Clock()
        s = Script(c, [(30 * G, 0)], runs=100)

        def broken():
            raise ValueError('baseline_unobservable')
        sup = rm.Supervisor(sample=s.sample, baseline=broken, sleep=c.sleep, monotonic=c.monotonic, wall=c.wall)
        r = sup.run(s.poll, s.interrupt, reference=[])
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
        sup = rm.Supervisor(sample=s.sample, baseline=flaky, sleep=c.sleep, monotonic=c.monotonic, wall=c.wall)
        r = sup.run(s.poll, s.interrupt, reference=[])
        self.assertIsNone(r['trigger'])
        self.assertEqual(r['exit']['returncode'], 0)


class AdmissionTest(unittest.TestCase):
    def run_admission(self, rows, baselines=None, free=30 * G):
        c = Clock()
        s = Script(c, rows, runs=0)
        seq = iter(baselines or [[], []])
        disk = lambda p: type('D', (), {'free': free})()
        return rm.admission('test', ['/x'], sample=s.sample, baseline=lambda: next(seq),
                            sleep=c.sleep, monotonic=c.monotonic, disk=disk)

    def test_isolated_swap_passes_policy_but_not_strict(self):
        rows = [(30 * G, 0)] * 10 + [(30 * G, 3)] * 30
        d = self.run_admission(rows)
        self.assertTrue(d['passed'])
        self.assertFalse(d['checks']['swap_strict_zero'])
        self.assertEqual(d['checks']['swap_max_consecutive_intervals'], 1)
        self.assertEqual(d['checks']['duration_s'], 60.0)

    def test_sustained_swap_low_ram_disk_and_baseline_fail(self):
        self.assertFalse(self.run_admission([(30 * G, n) for n in range(40)])['passed'])
        self.assertFalse(self.run_admission([(19 * G, 0)] * 40)['passed'])
        self.assertFalse(self.run_admission([(30 * G, 0)] * 40, free=19 * G)['passed'])
        row = dict(cid='a', status='running', oom_killed=False, health='healthy')
        changed = dict(row, health='unhealthy')
        self.assertFalse(self.run_admission([(30 * G, 0)] * 40, baselines=[[row], [changed]])['passed'])


if __name__ == '__main__':
    unittest.main()
