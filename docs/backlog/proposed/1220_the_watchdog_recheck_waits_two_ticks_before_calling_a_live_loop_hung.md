# 1220 — The watchdog's re-check waits two ticks before calling a live loop hung

> Package: AbstractGateway (`loop_watchdog.py`: `LoopWatchdog.check`)
> Type: reliability
> Status: proposed
> Created: 2026-12-04
> Priority: P2
> Labels: watchdog, sleep-wake, restart

## Summary

When the event loop's last tick is older than the limit (a hang, or the monotonic clock jumping on a wake from
sleep), the watcher waits ONE tick (`tick_s`, a tenth of the limit: 1 s by default, 50 ms in the tests) and calls the
loop hung when no new tick arrived. The loop ticks every `tick_s` plus its scheduling delay, so the window equals the
tick period: a live loop whose next tick lands just after the window is taken for a hung one.

Measured (0.27.0 release work, 2026-12-04; `scratch/gateway2/watchdog/probe.py`, the clock pushed 100 s back every
30 ms for 1.8 s, limit 0.5 s): with 22 CPU-bound processes on the machine, 1 of 80 trials reported a stall with the
one-tick window, 0 of 80 with a two-tick window; on a quiet machine 0 of 40 either way. The test
`test_r14_watchdog_sleep_wake.py::test_clock_jumps_with_a_live_loop_never_fire` failed once in a parallel full-suite
run for this reason; it now reports such a starved run as a timing budget.

What a false stall does to a user: the watcher's stall action runs (`_exit_after_stall`: an incident file, then the
gateway process exits and is restarted by its service), so a gateway that was working, for example right after the
computer wakes while other programs load the CPU, restarts and interrupts the runs and streams in flight.

## Scope

Re-check over two ticks (`(wait or self._stop.wait)(2 * self.tick_s)` in `LoopWatchdog.check`), keeping "no progress"
(the tick counter) as the only hang criterion; the backstop's grace (`BACKSTOP_GRACE_S`) stays longer than the new
window. A real hang is reported one tick later than today.

## Validation

The probe shows no false stall in 400 loaded trials; `test_r14_watchdog_sleep_wake.py` keeps its hang and backstop
tests green, and the clock-jump test passes under load without the timing escape.
