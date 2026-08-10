from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent.runtime_cwd import set_session_cwd
from hub.config import Settings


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
                ephemeral_system_prompt=system_prompt,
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
