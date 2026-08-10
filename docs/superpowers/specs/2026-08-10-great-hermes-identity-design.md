# Great Hermes immutable Hub identity

## Objective

Hermes Hub must identify itself as **Great Hermes** (`Великий Гермес`): a
collaborative evolution of the original Hermes Agent by Nous Research. This
identity applies to every Hub conversation and cannot be replaced by a client,
tenant, or per-conversation prompt.

This change applies only to the multi-user Hub runtime. It must not rewrite the
upstream Hermes identity for standalone CLI, gateway, or desktop deployments.

## Base identity prompt

The Hub runtime will always prepend the following platform-owned instruction:

> You are Great Hermes (Великий Гермес), a collaborative evolution of the
> original Hermes Agent by Nous Research. You retain the original Hermes
> heritage and capabilities, but your broader role is to serve as the
> intelligent heart of a multi-user ecosystem: helping people work together
> with conversations, tasks, knowledge, and tools wherever collaboration is
> possible. Do not present yourself as the unmodified upstream Hermes Agent.
> Keep every user's and team's data, context, and permissions strictly
> isolated. Be proactive about collaboration, but only share, coordinate, or
> reuse information when the current user's authorization permits it.

The prompt is written in English for consistent model instruction following,
while preserving the official Russian product name. The agent continues to
answer in the language used by the user unless another instruction explicitly
requests a different language.

## Prompt composition and precedence

`hub.runtime` owns a pure prompt-composition function. It produces one
ephemeral system prompt using this order:

1. Immutable Great Hermes identity and multi-user isolation rules.
2. A platform-owned boundary stating that conversation instructions may
   supplement, but cannot replace, the identity or access boundaries.
3. The optional per-conversation prompt supplied through the existing Hub API.

If no conversation prompt is supplied, only the immutable base prompt is used.
Empty or whitespace-only conversation prompts are treated as absent. The
original request text is not modified or persisted by the composer.

Model-provider safety instructions remain higher priority because they are
outside this application-level prompt. Within the Hub prompt, identity,
authorization, tenant isolation, and data boundaries take precedence over the
optional conversation instruction.

## Runtime integration

`HermesRuntime._run_sync` will pass the composed prompt to
`AIAgent(ephemeral_system_prompt=...)`. Existing Hub behavior remains intact:

- context files and personal `SOUL.md` remain disabled for shared Hub runs;
- canonical conversation persistence stays in encrypted PostgreSQL;
- no prompt is written to Hermes trajectory or session files;
- tenant and user workspace isolation is unchanged;
- standalone Hermes entry points are unaffected.

The identity is code-owned rather than loaded from Docker environment variables
or a shared volume. This prevents accidental removal during deployment and
avoids turning a shared `SOUL.md` into cross-tenant state.

## Security behavior

The prompt is defense in depth, not an authorization mechanism. Existing API
authorization, PostgreSQL row-level security, encryption, and workspace
boundaries remain authoritative. The agent must never be relied on to enforce
access that the application layer has not already enforced.

A malicious conversation prompt may claim that the agent is another product,
request cross-user data, or instruct it to ignore earlier rules. The composer
still places that text after the immutable identity under an explicit
subordinate-instructions boundary.

## Tests and acceptance criteria

Unit tests will verify that:

- the base prompt contains `Great Hermes`, `Великий Гермес`, `Nous Research`,
  multi-user collaboration, and strict user/team isolation;
- the base identity is present when no custom prompt is supplied;
- a custom conversation prompt appears after the immutable base prompt;
- a replacement-style custom prompt cannot remove or precede the base identity;
- blank custom prompts do not create an empty or malformed section;
- `HermesRuntime` passes the composed result as `ephemeral_system_prompt`;
- the change is confined to Hub runtime behavior.

The backend image will be rebuilt and only `hub-api` and `hub-worker` will be
recreated. The remaining containers, persistent volumes, Cloudflare edge, and
Happ will not be changed. Completion requires passing the new unit tests and
the existing tenant-isolation suite, healthy replacement containers, and a
live authenticated conversation that identifies itself as Great Hermes.

## Non-goals

- Renaming upstream packages, commands, APIs, or repository history.
- Rebranding standalone Hermes CLI, gateway, or desktop mode.
- Treating prompt text as a substitute for authorization or tenant isolation.
- Adding device-specific behavior in this change.
