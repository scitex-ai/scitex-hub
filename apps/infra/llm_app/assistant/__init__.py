"""The managed Hub assistant: its AI destinations, transport and app actions.

* ``destinations`` - the deployment's list of AI destinations a user may pick
  in the assistant pane (configuration, never hard-coded).
* ``transport`` - an OpenAI-compatible chat-completions client with the same
  guarantees as the SDK's (no proxy, no redirect), plus tool calls.
* ``actions`` - app actions the assistant runs for the user (Writer compile,
  Live Paper open, ...); each app contributes its own module.
* ``turn`` - one assistant turn: text, or tool calls then text.

How an app adds an action: docs/development/assistant-actions.md.
"""
