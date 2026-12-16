"""Interactive CLI runner with persistent SQLite sessions, tracing, and HITL resume."""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from typing import Any

from google.adk.runners import Runner
from google.genai import types

from canopy_watershed_planner.agent import create_app
from canopy_watershed_planner.config import get_settings
from canopy_watershed_planner.memory.async_consolidation import AsyncMemoryConsolidator
from canopy_watershed_planner.memory.session_store import (
    build_adk_memory_service,
    build_session_service,
)
from canopy_watershed_planner.observability.tracing import get_tracer


def _extract_confirmation_requests(event: Any) -> list[Any]:
    """Return any ADK ``adk_request_confirmation`` function calls emitted in an event."""
    calls: list[Any] = []
    content = getattr(event, "content", None)
    for part in getattr(content, "parts", None) or []:
        fc = getattr(part, "function_call", None)
        if fc is not None and getattr(fc, "name", "") == "adk_request_confirmation":
            calls.append(fc)
    return calls


async def run_interactive_cli(*, user_id: str, session_id: str) -> None:
    """Run an interactive terminal loop supporting HITL confirmation resume."""
    settings = get_settings()
    settings.hydrate_runtime_secrets(require_api_key=True)

    session_service = build_session_service(settings)
    adk_memory_service = build_adk_memory_service(settings)
    consolidator = AsyncMemoryConsolidator(adk_memory_service=adk_memory_service)
    adk_app = create_app(settings, memory_consolidator=consolidator)

    runner = Runner(
        app=adk_app,
        session_service=session_service,
        memory_service=adk_memory_service,
    )

    existing = await session_service.get_session(
        app_name=settings.app_name, user_id=user_id, session_id=session_id
    )
    if existing is None:
        await session_service.create_session(
            app_name=settings.app_name, user_id=user_id, session_id=session_id
        )

    tracer = get_tracer("canopy_watershed_planner.cli")
    print("Canopy & Watershed Planner (Veridian Valley — Synthetic Demo)")
    print(f"Session: {session_id} | User: {user_id} | Type 'exit' to quit.\n")

    try:
        while True:
            try:
                user_input = await asyncio.to_thread(input, "planner> ")
            except (EOFError, KeyboardInterrupt):
                print()
                break

            user_input = user_input.strip()
            if not user_input:
                continue
            if user_input.lower() in {"exit", "quit"}:
                break

            with tracer.start_as_current_span("cli.user_turn") as span:
                span.set_attribute("agent.session_id", session_id)
                message = types.Content(role="user", parts=[types.Part(text=user_input)])
                pending_confirmations: list[tuple[Any, str | None]] = []

                async for event in runner.run_async(
                    user_id=user_id, session_id=session_id, new_message=message
                ):
                    for fc in _extract_confirmation_requests(event):
                        pending_confirmations.append((fc, getattr(event, "invocation_id", None)))

                    if event.is_final_response() and event.content and event.content.parts:
                        text = "\n".join(p.text for p in event.content.parts if p.text)
                        if text:
                            print(f"\nassistant> {text}\n")

                # Handle any paused HITL confirmation requests before the next turn.
                for fc, invocation_id in pending_confirmations:
                    args = getattr(fc, "args", {}) or {}
                    hint = args.get("toolConfirmation", {}).get(
                        "hint", "Approve this high-stakes action?"
                    )
                    print(f"\n[HUMAN CONFIRMATION REQUIRED] {hint}")
                    decision_raw = (await asyncio.to_thread(input, "Approve? (yes/no): ")).strip()
                    approved = decision_raw.lower() in {"y", "yes"}
                    note = (
                        await asyncio.to_thread(input, "Optional approver note (Enter to skip): ")
                    ).strip()

                    response_content = types.Content(
                        role="user",
                        parts=[
                            types.Part(
                                function_response=types.FunctionResponse(
                                    id=getattr(fc, "id", None),
                                    name="adk_request_confirmation",
                                    response={
                                        "confirmed": approved,
                                        "payload": {"approver_note": note} if note else {},
                                    },
                                )
                            )
                        ],
                    )
                    resume_kwargs: dict[str, Any] = {
                        "user_id": user_id,
                        "session_id": session_id,
                        "new_message": response_content,
                    }
                    if invocation_id:
                        resume_kwargs["invocation_id"] = invocation_id

                    async for event in runner.run_async(**resume_kwargs):
                        if event.is_final_response() and event.content and event.content.parts:
                            text = "\n".join(p.text for p in event.content.parts if p.text)
                            if text:
                                print(f"\nassistant> {text}\n")

                # Async background sync to ADK MemoryService (non-blocking).
                updated_session = await session_service.get_session(
                    app_name=settings.app_name, user_id=user_id, session_id=session_id
                )
                await consolidator.schedule_adk_session_sync(updated_session)
    finally:
        await consolidator.flush(timeout_seconds=5.0)
        print("Session saved and background memory consolidation flushed. Goodbye!")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the Canopy & Watershed Planner multi-agent CLI (synthetic demo)."
    )
    parser.add_argument("--user-id", default="planner-demo", help="Logical planner user ID.")
    parser.add_argument(
        "--session-id",
        default=f"sess-{uuid.uuid4().hex[:8]}",
        help="Persistent session ID to create or resume.",
    )
    args = parser.parse_args(argv)
    asyncio.run(run_interactive_cli(user_id=args.user_id, session_id=args.session_id))
    return 0


if __name__ == "__main__":
    sys.exit(main())
