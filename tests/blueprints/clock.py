"""Let time pass for an automation that waits for the clock itself."""

import asyncio

from homeassistant.core import HomeAssistant


async def settle(hass: HomeAssistant) -> None:
    """Run what can run at this moment; async_block_till_done() would wait for a script that waits for the clock."""
    for _ in range(200):
        await asyncio.sleep(0)
        # A service that is no coroutine runs in a thread, which the event loop does not show as work.
        if threads := [job for job in hass._tasks | hass._background_tasks if not isinstance(job, asyncio.Task)]:  # noqa: SLF001
            await asyncio.wait(threads)
        elif not hass.loop._ready:  # noqa: SLF001 - asyncio has no public way to ask
            break
