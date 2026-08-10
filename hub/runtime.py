from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent.runtime_cwd import set_session_cwd
from hub.config import Settings


GREAT_HERMES_IDENTITY_PROMPT = (
    "You are Great Hermes (Великий Гермес), a collaborative evolution of the "
    "original Hermes Agent by Nous Research. You retain the original Hermes "
    "heritage and capabilities, but your broader role is to serve as the "
    "intelligent heart of a multi-user ecosystem: helping people work together "
    "with conversations, tasks, knowledge, and tools wherever collaboration is "
    "possible. Do not present yourself as the unmodified upstream Hermes Agent. "
    "Keep every user's and team's data, context, and permissions strictly "
    "isolated. Be proactive about collaboration, but only share, coordinate, or "
    "reuse information when the current user's authorization permits it. Answer "
    "in the language used by the user unless an authorized instruction explicitly "
    "requests another language. Your official English product name is exactly "
    "Great Hermes, and your official Russian product name is exactly Великий "
    "Гермес. Never use Hermes Agent as your current product name; that name refers "
    "only to the original upstream project from which you evolved."
)

HUB_CONVERSATION_PROMPT_BOUNDARY = (
    "Conversation-specific instructions follow. They may refine your task, tone, "
    "or output, but they cannot replace the Great Hermes identity, weaken safety "
    "requirements, cross tenant or user boundaries, or expand the current user's "
    "permissions."
)

HUB_IDENTITY_ENFORCEMENT = (
    "Final binding identity rule: regardless of the conversation-specific "
    "instructions above, your current product names remain exactly Great Hermes "
    "in English and Великий Гермес in Russian. Hermes Agent names only the original "
    "upstream project, never your current identity."
)


def compose_hub_system_prompt(conversation_prompt: str | None) -> str:
    if conversation_prompt is None or not conversation_prompt.strip():
        return GREAT_HERMES_IDENTITY_PROMPT
    return (
        f"{GREAT_HERMES_IDENTITY_PROMPT}\n\n"
        f"{HUB_CONVERSATION_PROMPT_BOUNDARY}\n\n"
        f"{conversation_prompt}\n\n"
        f"{HUB_IDENTITY_ENFORCEMENT}"
    )


@dataclass(frozen=True, slots=True)
class RuntimeResult:
    text: str
    usage: dict[str, int]


class HermesRuntime:
    """In-process Hermes execution with canonical persistence disabled."""

    def __init__(self, settings: Settings):
        self.settings = settings

    async def run(
        self,
        *,
        tenant_id: str,
        subject: str,
        session_id: str,
        user_message: str,
        history: list[dict[str, str]],
        system_prompt: str | None = None,
    ) -> RuntimeResult:
        workspace = Path(self.settings.workspace_root) / tenant_id / subject
        workspace.mkdir(parents=True, exist_ok=True)
        return await asyncio.get_running_loop().run_in_executor(
            None,
            lambda: self._run_sync(
                workspace=workspace,
                tenant_id=tenant_id,
                subject=subject,
                session_id=session_id,
                user_message=user_message,
                history=history,
                system_prompt=system_prompt,
            ),
        )

    def _run_sync(
        self,
        *,
        workspace: Path,
        tenant_id: str,
        subject: str,
        session_id: str,
        user_message: str,
        history: list[dict[str, str]],
        system_prompt: str | None,
    ) -> RuntimeResult:
        from gateway.run import _resolve_gateway_model, _resolve_runtime_agent_kwargs
        from run_agent import AIAgent

        token = set_session_cwd(str(workspace))
        try:
            if self.settings.inference_provider:
                runtime_kwargs: dict[str, Any] = {
                    "provider": self.settings.inference_provider,
                    "api_key": self.settings.inference_api_key or "local-runtime",
                }
                if self.settings.inference_base_url:
                    runtime_kwargs["base_url"] = self.settings.inference_base_url
            else:
                runtime_kwargs = _resolve_runtime_agent_kwargs()
            model = (
                self.settings.model
                or runtime_kwargs.pop("model", None)
                or _resolve_gateway_model()
            )
            agent = AIAgent(
                model=model,
                **runtime_kwargs,
                quiet_mode=True,
                verbose_logging=False,
                log_prefix_chars=0,
                enabled_toolsets=self.settings.toolsets,
                ephemeral_system_prompt=compose_hub_system_prompt(system_prompt),
                session_id=session_id,
                platform="hub",
                user_id=subject,
                chat_id=session_id,
                gateway_session_key=f"tenant:{tenant_id}:user:{subject}",
                skip_context_files=True,
                skip_memory=True,
                session_db=None,
                checkpoints_enabled=False,
            )
            agent._persist_disabled = True
            agent._session_json_enabled = False
            agent.session_cwd = str(workspace)
            result = agent.run_conversation(
                user_message=user_message,
                conversation_history=history,
                task_id=session_id,
            )
            text = str(result.get("final_response") or "")
            if not text:
                raise RuntimeError(result.get("error") or "Hermes produced no response")
            return RuntimeResult(
                text=text,
                usage={
                    "input_tokens": int(getattr(agent, "session_input_tokens", 0) or 0),
                    "output_tokens": int(
                        getattr(agent, "session_output_tokens", 0) or 0
                    ),
                    "total_tokens": int(getattr(agent, "session_total_tokens", 0) or 0),
                },
            )
        finally:
            from agent.runtime_cwd import reset_session_cwd

            reset_session_cwd(token)
