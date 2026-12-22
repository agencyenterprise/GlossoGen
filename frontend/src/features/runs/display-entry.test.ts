import { describe, expect, it } from "vitest";
import type { components } from "@/types/api.gen";
import { DEFAULT_SCENARIO_PLUGIN } from "./default-plugin";
import { mergeEntries, notificationDisplaysByCallKey } from "./display-entry";
import type { ScenarioPlugin } from "./scenario-plugin";
import { toolCallKey } from "./tool-call-key";
import { isScenarioTool } from "./tool-visibility";

type ToolUseEntry = components["schemas"]["ToolUseEntry"];

const WAKE_RESULT = JSON.stringify({
  type: "wake",
  wake_reasons: ["new_notification"],
  round: 1,
  waited_seconds: 0,
  workspace: "Woke: new_notification.\nDepot now (v0): r1=8",
  lifecycle: [],
});

function readNotifications(agentId: string, callId: string, result: string): ToolUseEntry {
  return {
    message_id: `tool-${agentId}-${callId}`,
    sender_agent_id: agentId,
    timestamp: "2026-10-09T06:14:00.000Z",
    round_number: 1,
    tool_name: "read_notifications",
    arguments: {},
    result,
    call_id: callId,
    result_timestamp: "2026-10-09T06:14:01.000Z",
    result_round_number: 1,
  };
}

describe.each(["read_notifications", "finish_round", "read_channel"])(
  "%s notifications",
  toolName => {
    function wake(callId: string, result: string): ToolUseEntry {
      return { ...readNotifications("crafter_1", callId, result), tool_name: toolName };
    }

    it("is hidden with the platform tools by default", () => {
      expect(isScenarioTool(toolName)).toBe(false);
    });
    it("is split from its call and paired by its call key whatever its type", () => {
      const entries = mergeEntries([], [], [wake("c1", WAKE_RESULT)], [], [], {}, {}, {});
      const call = entries.find(e => e.is_tool_use);
      const result = entries.find(e => e.is_notification_result);
      expect(call?.paired_message_id).toBe(result?.message_id);
      expect(result?.paired_message_id).toBe(call?.message_id);
      expect(result?.call_key).toBe(toolCallKey("crafter_1", "c1"));
      expect(result?.notification_display).toBeNull();
    });

    it("carries the plug-in's rendering when the plug-in renders it", () => {
      const plugin: ScenarioPlugin = {
        ...DEFAULT_SCENARIO_PLUGIN,
        renderNotification: ({ payload }) => (payload.type === "wake" ? "rendered wake" : null),
      };
      const toolUse = [
        wake("c1", WAKE_RESULT),
        wake("c2", JSON.stringify({ type: "no_activity", detail: "No new messages." })),
        wake("c3", "not json"),
      ];
      const displays = notificationDisplaysByCallKey(toolUse, plugin);
      expect(displays).toEqual({ [toolCallKey("crafter_1", "c1")]: "rendered wake" });
      const entries = mergeEntries([], [], toolUse, [], [], {}, {}, displays);
      const rendered = entries.find(
        e => e.is_notification_result && e.call_key === toolCallKey("crafter_1", "c1")
      );
      expect(rendered?.notification_display).toBe("rendered wake");
      expect(
        entries.some(e => e.is_notification_result && e.call_key === toolCallKey("crafter_1", "c3"))
      ).toBe(false);
    });
  }
);

it("keeps an ordinary channel read and its messages in one entry", () => {
  const result = JSON.stringify({ current_round: 1, messages: [] });
  const read = { ...readNotifications("crafter_1", "r1", result), tool_name: "read_channel" };
  const entries = mergeEntries([], [], [read], [], [], {}, {}, {});
  expect(entries.map(entry => entry.tool_result)).toEqual([result]);
});

describe("two agents that log the same call_id", () => {
  it("keep their own call keys and their own judge verdicts", () => {
    const toolUse = [
      readNotifications("player_a", "read_notifications:28", WAKE_RESULT),
      readNotifications("player_b", "read_notifications:28", WAKE_RESULT),
    ];
    const verdictA = { expected_actions: "a", judge_match: true, judge_explanation: "a" };
    const verdictB = { expected_actions: "b", judge_match: false, judge_explanation: "b" };
    const entries = mergeEntries(
      [],
      [],
      toolUse,
      [],
      [],
      {
        [toolCallKey("player_a", "read_notifications:28")]: verdictA,
        [toolCallKey("player_b", "read_notifications:28")]: verdictB,
      },
      {},
      {}
    );
    const calls = entries.filter(e => e.is_tool_use);
    expect(calls.map(e => [e.sender_agent_id, e.judge_metadata])).toEqual([
      ["player_a", verdictA],
      ["player_b", verdictB],
    ]);
    const keys = entries.filter(e => e.is_notification_result).map(e => e.call_key);
    expect(new Set(keys).size).toBe(2);
  });
});

describe("an unrecognized event", () => {
  it("takes its place among the run's activity by round and timestamp", () => {
    const entries = mergeEntries(
      [],
      [],
      [
        readNotifications("crafter_1", "c1", WAKE_RESULT),
        readNotifications("crafter_1", "c2", "not json"),
      ],
      [],
      [
        {
          event_id: "gone-1",
          event_type: "gone_board_dealt",
          round_number: 1,
          timestamp: "2026-10-09T06:14:00.500Z",
          payload: { event_type: "gone_board_dealt", board: [1] },
        },
      ],
      {},
      {},
      {}
    );
    expect(entries.map(e => (e.is_unrecognized ? e.event_type : e.message_id))).toEqual([
      "tool-crafter_1-c1",
      "tool-crafter_1-c2",
      "gone_board_dealt",
      "tool-crafter_1-c1-result",
    ]);
    const unrecognized = entries.find(e => e.is_unrecognized)!;
    expect(unrecognized.sender_agent_id).toBe("");
    expect(unrecognized.channel_ids).toEqual([]);
    expect(unrecognized.payload).toEqual({ event_type: "gone_board_dealt", board: [1] });
  });
});
