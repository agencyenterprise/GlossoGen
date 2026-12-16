"""The ``modal`` backend: the app that grpo_app.py deploys, with its policy server and trainer.

The policy server plays adapter k of a run under the model name ``<run>-step<k>``
(adapter_names.py), and loads an adapter when the loop writes an ``AdapterRequest`` into the
app's control Dict. The trainer saves each adapter on the app's volume, and the run's settings in
``runs/<run>/settings.json`` there. The app runs from ``modal deploy`` to ``modal app stop``, so
``start`` and ``stop`` open and close nothing.
"""

import asyncio
import json
import time
import uuid
from typing import Any

from adapter_loader import ADAPTER_REQUEST_KEY, ADAPTER_RESULT_KEY, AdapterRequest, AdapterResult
from adapter_names import adapter_path, model_name
from grpo_records import TrainingSequence
from loop_services import PolicyServer, StartFrom, TrainedStep
from partner import Partner

import modal

ADAPTER_LOAD_WAIT_SECONDS = 1800


def kept_names(*, run_name: str, keep: list[int], partner: Partner | None) -> tuple[str, ...]:
    """The model names of the run's adapters ``keep`` and of the partner's adapter, if any."""
    names = [model_name(run_name=run_name, step=kept) for kept in keep]
    if partner is not None and partner.adapter is not None:
        names.append(partner.adapter.model_name())
    return tuple(names)


def adapter_requests(
    *, run_name: str, step: int, keep: list[int], partner: Partner | None
) -> list[AdapterRequest]:
    """The requests that load the partner's adapter, if it has one, then adapter ``step``, each
    keeping the adapters ``keep`` and the partner's."""
    names = kept_names(run_name=run_name, keep=keep, partner=partner)
    requests = []
    if partner is not None and partner.adapter is not None:
        requests.append(
            AdapterRequest(
                id=str(uuid.uuid4()),
                name=partner.adapter.model_name(),
                path=partner.adapter.path(),
                keep=names,
            )
        )
    requests.append(
        AdapterRequest(
            id=str(uuid.uuid4()),
            name=model_name(run_name=run_name, step=step),
            path=adapter_path(run_name=run_name, step=step),
            keep=names,
        )
    )
    return requests


def start_from_json(*, start_from: StartFrom | None) -> str:
    """The adapter that the trainer's ``initialize`` starts from as JSON, ``null`` for the
    untrained adapter."""
    if start_from is None:
        return "null"
    return json.dumps(start_from._asdict())


def partner_json(*, partner: Partner | None) -> str:
    """The partner as JSON, ``null`` without one."""
    if partner is None:
        return "null"
    return partner.model_dump_json()


class ModalBackend:
    """The deployed app of ``app_name``, for the training run ``run_name``."""

    def __init__(self, *, app_name: str, run_name: str) -> None:
        self._app_name = app_name
        self._run_name = run_name
        self._requests = asyncio.Lock()

    async def start(self) -> None:
        """Nothing to open: the deploy started the app."""

    async def stop(self, *, failed: bool) -> None:
        """Nothing to close: the app runs until ``modal app stop``."""
        _ = failed

    async def initialize(self, *, partner: Partner | None, start_from: StartFrom | None) -> str:
        """Create the training run on the trainer, which saves adapter 0 and the run's
        settings on the volume."""
        trainer = modal.Cls.from_name(self._app_name, "Trainer")(run_name=self._run_name)
        return await trainer.initialize.remote.aio(
            partner=partner_json(partner=partner),
            start_from=start_from_json(start_from=start_from),
        )

    async def policy_server(self) -> PolicyServer:
        """The ``/v1`` URL of the policy server of the deployed app. The games send the
        ``SELF_HOSTED_API_KEY`` of this process's environment."""
        url = await modal.Function.from_name(self._app_name, "serve").get_web_url.aio()
        if url is None:
            raise RuntimeError(f"{self._app_name}'s serve function has no web URL; is it deployed?")
        return PolicyServer(url=f"{url}/v1", environment={})

    async def policy_model(self, *, step: int) -> str:
        """``<run>-step<step>``, the name under which the policy server plays the adapter."""
        return model_name(run_name=self._run_name, step=step)

    async def load_adapter(self, *, step: int, keep: list[int], partner: Partner | None) -> None:
        """Write each request into the control Dict in turn, and wait until the loader reports
        it."""
        control = modal.Dict.from_name(f"{self._app_name}-adapters", create_if_missing=True)
        requests = adapter_requests(run_name=self._run_name, step=step, keep=keep, partner=partner)
        async with self._requests:
            for request in requests:
                await control.put.aio(ADAPTER_REQUEST_KEY, request)
                result = await self._wait_for_result(control=control, request=request)
                if not result.loaded:
                    raise RuntimeError(
                        f"loading {request.name} failed: {result.status} {result.body}"
                    )
                print(f"loaded {request.name}", flush=True)

    async def _wait_for_result(self, *, control: Any, request: AdapterRequest) -> AdapterResult:
        """The loader's result for ``request``, once the loader writes it."""
        deadline = time.monotonic() + ADAPTER_LOAD_WAIT_SECONDS
        while time.monotonic() < deadline:
            result = await control.get.aio(ADAPTER_RESULT_KEY)
            if isinstance(result, AdapterResult) and result.id == request.id:
                return result
            await asyncio.sleep(5)
        raise RuntimeError(f"the policy server did not load {request.name} in time")

    async def train_step(
        self, *, step: int, sequences: list[TrainingSequence], run_ids: list[str]
    ) -> TrainedStep:
        """One step of the deployed trainer; the adapter's address is its path on the volume."""
        trainer = modal.Cls.from_name(self._app_name, "Trainer")(run_name=self._run_name)
        metrics = await trainer.train_step.remote.aio(
            step=step, sequences=sequences, run_ids=run_ids
        )
        return TrainedStep(
            metrics=metrics, adapter=adapter_path(run_name=self._run_name, step=step)
        )

    async def run_partner(self) -> Partner | None:
        """The partner in the run's ``settings.json`` on the app's volume."""
        volume = modal.Volume.from_name(self._app_name)
        path = f"runs/{self._run_name}/settings.json"
        data = b""
        async for chunk in volume.read_file.aio(path):
            data += chunk
        run_settings = json.loads(data)
        if "partner" not in run_settings:
            raise ValueError(f"{path} on {self._app_name} names no partner, not even null")
        if run_settings["partner"] is None:
            return None
        return Partner.model_validate(run_settings["partner"])
