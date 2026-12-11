import { afterEach, describe, expect, it } from "vitest";
import { convertModernTraceToOpt } from "../js/modernTraceAdapter";
import { ExecutionVisualizer } from "../js/pytutor";

function frame(callId: number, line: number, n = 1) {
  return {
    callId,
    methodName: "visit",
    line,
    locals: [{ name: "n", type: "int", value: n }],
  };
}

function convertStacks(stacks: ReturnType<typeof frame>[][]) {
  return convertModernTraceToOpt({
    code: "class Driver { void visit(int n) { visit(n - 1); } }",
    steps: stacks.map(callStack => ({ line: callStack[callStack.length - 1].line, callStack })),
  }).trace as any[];
}

describe("modern invocation identity", () => {
  it("retains an invocation's identity as its source line and locals change", () => {
    const steps = convertStacks([[frame(41, 3, 1)], [frame(41, 4, 2)]]);
    const first = steps[0].stack_to_render[0];
    const next = steps[1].stack_to_render[0];

    expect(first.frame_id).toBe(41);
    expect(next.frame_id).toBe(first.frame_id);
    expect(next.unique_hash).toBe(first.unique_hash);
    expect(next.func_name).toBe("visit:4");
    expect(next.encoded_locals.n).toBe(2);
  });

  it("distinguishes recursion and later calls at the same depth and source line", () => {
    const steps = convertStacks([
      [frame(41, 3), frame(42, 3)],
      [frame(41, 4)],
      [frame(41, 3), frame(43, 3)],
    ]);
    const outer = steps[0].stack_to_render[0];
    const recursive = steps[0].stack_to_render[1];
    const later = steps[2].stack_to_render[1];

    expect(recursive.frame_id).toBe(42);
    expect(recursive.unique_hash).not.toBe(outer.unique_hash);
    expect(steps[1].stack_to_render[0].unique_hash).toBe(outer.unique_hash);
    expect(later.frame_id).toBe(43);
    expect(later.unique_hash).not.toBe(recursive.unique_hash);
  });

  it("preserves a zero call ID even when the frame is not at stack index zero", () => {
    const steps = convertStacks([[frame(41, 3), frame(0, 3)]]);
    expect(steps[0].stack_to_render.map((entry: any) => entry.frame_id)).toEqual([41, 0]);
    expect(steps[0].stack_to_render[1].unique_hash)
      .not.toBe(steps[0].stack_to_render[0].unique_hash);
  });

  it("continues to adapt saved legacy traces without call IDs", () => {
    const legacy = {
      code: "",
      steps: [{ line: 4, callStack: [
        { methodName: "main", line: 2 },
        { methodName: "visit", line: 4, locals: [{ name: "n", value: 7 }] },
      ] }],
    };
    const original = structuredClone(legacy);
    const frames = (convertModernTraceToOpt(legacy).trace as any[])[0].stack_to_render;

    expect(frames.map((entry: any) => entry.frame_id)).toEqual([0, 1]);
    expect(frames.map((entry: any) => entry.unique_hash)).toEqual(["main:2:0", "visit:4:1"]);
    expect(frames[1].encoded_locals.n).toBe(7);
    expect(legacy).toEqual(original);
  });
});

describe("modern invocation frames during playback", () => {
  afterEach(() => { document.body.innerHTML = ""; });

  it("updates a live frame in place and removes returned recursive invocations", () => {
    document.body.innerHTML = '<div id="modern-invocations"></div>';
    const container = document.getElementById("modern-invocations")!;
    const stacks = [
      [frame(41, 3, 2)],
      [frame(41, 4, 2), frame(42, 3, 1)],
      [frame(41, 4, 2), frame(42, 4, 0)],
      [frame(41, 5, 2)],
      [frame(41, 4, 2), frame(43, 3, 1)],
    ];
    const visualizer = new ExecutionVisualizer(container.id, {
      code: "class Driver { void visit(int n) { visit(n - 1); } }",
      trace: convertStacks(stacks),
    }, { lang: "java", hideCode: true, disableHeapNesting: true });

    const outer = container.querySelector('[data-frame_id="41"]');
    expect(outer).not.toBeNull();
    visualizer.renderStep(1);
    const recursive = container.querySelector('[data-frame_id="42"]');
    expect(recursive).not.toBeNull();
    expect(container.querySelector('[data-frame_id="41"]')).toBe(outer);

    visualizer.renderStep(2);
    expect(container.querySelector('[data-frame_id="42"]')).toBe(recursive);
    expect(recursive!.querySelector(".stackFrameHeader")?.textContent).toBe("visit:4");
    expect(recursive!.querySelector(".stackFrameValue")?.textContent).toBe("0");

    visualizer.renderStep(3);
    expect(container.querySelector('[data-frame_id="42"]')).toBeNull();
    expect(container.querySelector('[data-frame_id="41"]')).toBe(outer);
    expect(outer!.querySelector(".stackFrameHeader")?.textContent).toBe("visit:5");

    visualizer.renderStep(4);
    const later = container.querySelector('[data-frame_id="43"]');
    expect(later).not.toBeNull();
    expect(later).not.toBe(recursive);
    expect(container.querySelector('[data-frame_id="41"]')).toBe(outer);

    visualizer.renderStep(2);
    expect(container.querySelector('[data-frame_id="43"]')).toBeNull();
    expect(container.querySelector('[data-frame_id="42"] .stackFrameValue')?.textContent)
      .toBe("0");
    expect(container.querySelector('[data-frame_id="41"]')).toBe(outer);
  });
});
