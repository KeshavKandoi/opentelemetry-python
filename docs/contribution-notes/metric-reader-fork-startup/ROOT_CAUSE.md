# How a child ticker can keep waiting on a replaced lock

## The owner disappears

A parent collection thread acquires the synchronous consumer lock before calling an observable callback. Another thread forks while that callback is running. Only the thread that called fork survives in the child. It inherits a copy of the locked object. Releasing the parent lock later changes the parent's memory alone.

Python invokes [after-in-child callbacks](https://docs.python.org/3/library/os.html#os.register_at_fork) in registration order. A restarted thread may run while later callbacks are pending. A lock replacement changes what a future attribute lookup finds. A thread already waiting inside the old lock's acquire operation still has a reference to the old object. Its original owner can never release it in this process.

## Execution sequence

| Step | PR #5788 baseline | This branch |
| --- | --- | --- |
| Reader construction | Starts the parent ticker and registers child export-lock reset and immediate restart. | Starts the parent ticker as before. Its early hook replaces the export lock. A never-attached active reader can restart here. |
| Provider creation | The measurement consumer registers its lock reset after the reader. The provider registers after binding readers. | The consumer registers its reset and the provider registers its lock and resource refresh before binding readers. |
| Callback binding | The reader already has its startup hook. | A non-null collection callback registers deferred startup once per finite periodic reader. This also covers readers added later. |
| Child initialization | The ticker can run before the consumer or provider hook. | Consumer storage, view matches, aggregations and supported reservoirs reset through #5788. The provider recreates its locks and refreshes process identity. An attached reader can then start. |
| First collection | The ticker can wait forever on an inherited lock or observe the parent's instance identity. | The ticker enters through the child consumer. Parent registration and collection continue independently. |

The blocking path is `PeriodicExportingMetricReader._ticker → MetricReader.collect → SynchronousMeasurementConsumer.collect → with self._lock`. Collection can also acquire storage, view and aggregation locks. Export follows collection under the reader's export lock. One reader suffices to expose the race. An exporter retry can delay a timed join and still eventually progress. A shutdown return alone says little about whether the daemon actually stopped.

## Why two callbacks are needed

A reader can exist before a provider. Its construction hook uses a weak reference and replaces the export lock. The late callback is registered when the provider supplies a collector. Each callback checks current state at fork. The SDK's existing `Once` primitive serializes the registration attempt. The registration flag records a successful registration even if the collection callback is removed later.

| State at fork | Expected child ticker starts | Reason |
| --- | ---: | --- |
| Finite interval, never attached, active | 1 | Early hook retains standalone behavior. |
| Attached and active | 1 | Late hook sees a current collector. |
| Detached before shutdown completes | 0 | Registration history excludes the early path. The late hook finds no collector. |
| Callback replaced or set repeatedly | 1 | Registration runs once. The ticker sees the current callback. |
| Infinite interval or already shut down | 0 | There is no periodic worker to restart. |

The first ordering patch restarted twice in the removal window and registered extra callbacks on repeated binding. The hardening change adds the registration flag and the once-only guard. Python retains registered hook wrappers for the process lifetime. Weak references let readers be collected but leave those wrappers registered. A CPU cost at fork is possible for processes that create many readers.

## Review boundaries

No wait loop, startup sleep or additional measurement-path lock is required. The 150 ms delay in the [diagnostic probe](replay/fork_probe.py) deliberately exposes the scheduling window. The repository regression observes thread startup directly. Neither check proves safety of arbitrary user callbacks, custom exporter locks or a fork midway through every possible SDK mutation. Lock replacement also carries forward aggregation data. Pending delta ownership is a separate question.
