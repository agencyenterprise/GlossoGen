/**
 * The key that names one tool call within a run: its agent id and its `call_id`.
 *
 * A provider numbers `call_id` within one agent's conversation, so two agents of
 * a run can log the same `call_id`. The backend keys the `*_by_call_key` maps in
 * `scenario_extras` with the same key, built by `glossogen.models.tool_call_key`.
 */
export function toolCallKey(agentId: string, callId: string): string {
  return `${agentId}/${callId}`;
}
