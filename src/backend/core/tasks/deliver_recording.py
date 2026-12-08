"""Task delivering a finished recording, by the backend chosen when it started."""

from core.recording.delivery import runner
from core.tasks._task import task


# The runner decides whether another attempt is worth it, not max_retries.
@task(bind=True, max_retries=None)
def deliver_recording(self, delivery_id: str) -> bool:
    """Deliver a recording, see `core.recording.delivery.runner.deliver`.

    A delivery failing temporarily is tried again later with Celery's retry,
    unless the task is called directly, e.g. when Celery is off.
    """
    if self.request.called_directly:
        return runner.deliver(delivery_id)

    return runner.deliver(
        delivery_id,
        self.request.retries + 1,
        schedule_retry=lambda countdown: self.retry(countdown=countdown),
    )
