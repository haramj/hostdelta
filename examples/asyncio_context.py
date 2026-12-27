#!/usr/bin/env python3
"""Emit synthetic, interleaved job records to stdout; no collector required."""
import asyncio

from hostdelta.telemetry import StructuredLogger, bind_context


async def main():
    log = StructuredLogger("demo-worker", environment="development")
    inventory_started = asyncio.Event()
    shipment_started = asyncio.Event()
    inventory_done = asyncio.Event()

    async def inventory():
        with bind_context(run_id="inventory-demo", trace_id="1" * 32):
            log.event("inventory.started")
            inventory_started.set()
            await shipment_started.wait()
            log.event("inventory.finished")
        log.event("inventory.restored")
        inventory_done.set()

    async def shipment():
        await inventory_started.wait()
        try:
            with bind_context(run_id="shipment-demo", trace_id="2" * 32):
                with log.operation("shipment.check"):
                    shipment_started.set()
                    await inventory_done.wait()
                    raise ValueError("Synthetic shipment mismatch")
        except ValueError:
            # The operation already logged the error; this is the parent's context.
            log.event("shipment.handled")

    with bind_context(run_id="batch-demo", trace_id="a" * 32):
        await asyncio.gather(inventory(), shipment())
        log.event("batch.finished")
    log.event("worker.ready")


if __name__ == "__main__":
    asyncio.run(main())
