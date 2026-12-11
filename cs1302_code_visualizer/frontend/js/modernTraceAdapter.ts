/**
 * @fileoverview Modern Trace Format Adapter.
 * Converts code-tracer modern JSON format into the OPT execution visualizer trace format.
 */

/**
 * Represents a local variable in modern trace format.
 */
export interface ModernLocal {
  name: string;
  type?: string;
  value: unknown;
  final?: boolean;
}

/**
 * Represents a call stack frame in modern trace format.
 */
export interface ModernFrame {
  callId?: number;
  methodName: string;
  line: number;
  isHighlighted?: boolean;
  this?: { ref: number | string | null } | null;
  locals?: ModernLocal[];
}

/**
 * Represents an instance field in modern trace format.
 */
export interface ModernField {
  name: string;
  type?: string;
  value?: unknown;
  final?: boolean;
}

/**
 * Represents a heap object in modern trace format.
 */
export interface ModernHeapObject {
  id: number | string;
  type?: string;
  kind?: "object" | "array" | "string" | "box" | "primitive" | "color" | "lambda" | string;
  fields?: ModernField[];
  elements?: unknown[];
  value?: unknown;
  sam?: string;
}

/**
 * Represents a static class group in modern trace format.
 */
export interface ModernStaticGroup {
  className: string;
  fields?: ModernField[];
}

/**
 * Represents a single execution step in modern trace format.
 */
export interface ModernStep {
  step?: number;
  line: number;
  event?: string;
  method?: string;
  callStack?: ModernFrame[];
  statics?: (ModernStaticGroup | ModernField)[];
  heap?: Record<string, ModernHeapObject>;
  stdout?: string;
  stderr?: string;
  stdinConsumed?: string;
  stdinOffset?: number;
}

/**
 * Root trace payload in modern trace format.
 */
export interface ModernTrace {
  code: string;
  format?: string;
  steps?: ModernStep[];
  breakpoints?: Record<string, ModernStep | ModernStep[]>;
  stdin?: string;
}

/**
 * Type guard checking if input trace payload follows the modern format.
 * @param trace Input trace object.
 * @return True if trace matches modern format.
 */
export function isModernTrace(trace: unknown): trace is ModernTrace {
  if (!trace || typeof trace !== "object") {
    return false;
  }
  const t = trace as Record<string, unknown>;
  if (t["format"] === "modern") {
    return true;
  }
  if (Array.isArray(t["steps"]) && !Array.isArray(t["trace"])) {
    return true;
  }
  if (
    t["breakpoints"] &&
    typeof t["breakpoints"] === "object" &&
    !Array.isArray(t["trace"])
  ) {
    return true;
  }
  return false;
}

/**
 * Encodes a modern value into an OPT value representation.
 * @param val The value to encode.
 * @return The OPT-encoded value.
 */
export function encodeValue(val: unknown, type?: string): unknown {
  if (type === "char" && typeof val === "string") return ["CHAR-LITERAL", val];
  if (val === null || val === undefined) {
    return null;
  }
  if (typeof val === "object") {
    const v = val as Record<string, unknown>;
    if ("ref" in v) {
      if (v["ref"] === null || v["ref"] === undefined) {
        return null;
      }
      return ["REF", v["ref"]];
    }
  }
  return val;
}

/** Preserve the primitive type of scalar payloads represented as JSON strings. */
function encodeBoxedValue(value: unknown, type: string): unknown {
  if (/^(java\.lang\.)?Character$/.test(type)) {
    return encodeValue(value, "char");
  }
  if (/^(java\.lang\.)?(Float|Double)$/.test(type) &&
      (value === "NaN" || value === "Infinity" || value === "-Infinity")) {
    return ["NUMBER-LITERAL", value];
  }
  return encodeValue(value);
}

/**
 * Converts a modern trace payload into an OPT trace payload.
 * @param modernTrace Modern trace payload.
 * @return OPT compatible trace object.
 */
export function convertModernTraceToOpt(modernTrace: ModernTrace): Record<string, unknown> {
  const code = modernTrace.code || "";
  let modernSteps: ModernStep[] = [];

  if (Array.isArray(modernTrace.steps)) {
    modernSteps = modernTrace.steps;
  } else if (
    modernTrace.breakpoints &&
    typeof modernTrace.breakpoints === "object"
  ) {
    Object.values(modernTrace.breakpoints).forEach((bpVal) => {
      if (Array.isArray(bpVal)) {
        modernSteps.push(...bpVal);
      } else if (bpVal && typeof bpVal === "object") {
        modernSteps.push(bpVal as ModernStep);
      }
    });
  }

  const optTrace = modernSteps.map((step) => {
    const optStep: Record<string, any> = {
      event: step.event || "step_line",
      line: step.line,
      func_name: step.method || "main",
      stdout: step.stdout ?? "",
      stderr: step.stderr ?? "",
      stdinConsumed: step.stdinConsumed ?? "",
      stdinOffset: step.stdinOffset ?? 0,
      file: null,
      stack_to_render: [],
      globals: Object.create(null),
      globals_attrs: Object.create(null),
      ordered_globals: [],
      heap: Object.create(null),
      heap_attrs: Object.create(null),
    };

    // 1. Convert call stack
    if (Array.isArray(step.callStack)) {
      step.callStack.forEach((frame, frameIdx) => {
        const encodedLocals: Record<string, unknown> = Object.create(null);
        const localsAttrs: Record<string, unknown> = Object.create(null);
        const orderedVarnames: string[] = [];

        const receiverId = frame.this?.ref;
        const hasReceiver = receiverId !== null && receiverId !== undefined;
        if (hasReceiver) {
          orderedVarnames.push("this");
          encodedLocals.this = encodeValue(frame.this);
          localsAttrs.this = {
            type: step.heap?.[receiverId]?.type ??
              frame.locals?.find((local) => local.name === "this")?.type,
            final: false,
          };
        }

        if (Array.isArray(frame.locals)) {
          frame.locals.forEach((loc) => {
            if (loc.name === "this" && hasReceiver) return;
            orderedVarnames.push(loc.name);
            encodedLocals[loc.name] = encodeValue(loc.value, loc.type);
            localsAttrs[loc.name] = {
              type: loc.type,
              final: loc.final ?? false,
            };
          });
        }

        optStep["stack_to_render"].push({
          func_name: `${frame.methodName}:${frame.line}`,
          line: frame.line,
          is_highlighted:
            frame.isHighlighted ?? (frameIdx === step.callStack!.length - 1),
          is_zombie: false,
          is_parent: false,
          frame_id: frame.callId ?? frameIdx,
          unique_hash: frame.callId != null
            ? `call:${frame.callId}`
            : `${frame.methodName}:${frame.line}:${frameIdx}`,
          parent_frame_id_list: [],
          encoded_locals: encodedLocals,
          locals_attrs: localsAttrs,
          ordered_varnames: orderedVarnames,
          file: null,
        });
      });
    }

    // 2. Convert statics to globals
    if (Array.isArray(step.statics)) {
      step.statics.forEach((staticGroup) => {
        if ("name" in staticGroup) {
          const globalKey = staticGroup.name;
          optStep["ordered_globals"].push(globalKey);
          optStep["globals"][globalKey] = encodeValue(staticGroup.value, staticGroup.type);
          optStep["globals_attrs"][globalKey] = {
            type: staticGroup.type,
            final: staticGroup.final ?? false,
          };
          return;
        }
        const rawName = staticGroup.className || "";
        const className = rawName.split(".").pop() || rawName;
        if (Array.isArray(staticGroup.fields)) {
          staticGroup.fields.forEach((f) => {
            const globalKey = className ? `${className}.${f.name}` : f.name;
            optStep["ordered_globals"].push(globalKey);
            optStep["globals"][globalKey] = encodeValue(f.value, f.type);
            optStep["globals_attrs"][globalKey] = {
              type: f.type,
              final: f.final ?? false,
            };
          });
        }
      });
    }

    // 3. Convert heap
    if (step.heap && typeof step.heap === "object") {
      Object.entries(step.heap).forEach(([idStr, heapObj]) => {
        if (!heapObj || typeof heapObj !== "object") {
          optStep["heap"][idStr] = heapObj;
          return;
        }

        const kind = heapObj.kind;
        const objType = heapObj.type || "Object";

        if (kind === "array" && Array.isArray(heapObj.elements)) {
          optStep["heap"][idStr] = ["LIST", ...heapObj.elements.map(v => encodeValue(v, objType === "char[]" ? "char" : undefined))];
          optStep["heap_attrs"][idStr] = { type: objType };
        } else if (kind === "string") {
          optStep["heap"][idStr] = [
            "INSTANCE",
            "String",
            ["___NO_LABEL!___", heapObj.value ?? ""],
          ];
          optStep["heap_attrs"][idStr] = { type: "java.lang.String" };
        } else if (kind === "object" && Array.isArray(heapObj.fields)) {
          const fieldEntries = heapObj.fields.map((f) => [
            f.name,
            encodeValue(f.value, f.type),
          ]);
          optStep["heap"][idStr] = ["INSTANCE", objType, ...fieldEntries];
          optStep["heap_attrs"][idStr] = {
            type: heapObj.fields.map((f) => f.type),
            final: heapObj.fields.map((f) => f.final ?? false),
          };
        } else if (kind === "box" || kind === "primitive") {
          optStep["heap"][idStr] = [
            "INSTANCE",
            objType,
            [kind === "box" ? "___NO_LABEL!___" : "value", encodeBoxedValue(heapObj.value, objType)],
          ];
          optStep["heap_attrs"][idStr] = { type: objType };
        } else if (kind === "color") {
          optStep["heap"][idStr] = [
            "COLOR",
            objType,
            typeof heapObj.value === "string" ? heapObj.value : "",
          ];
          optStep["heap_attrs"][idStr] = { type: objType };
        } else if (kind === "lambda") {
          const sam =
            typeof heapObj.sam === "string"
              ? heapObj.sam
              : typeof heapObj.value === "string"
                ? heapObj.value
                : "";
          optStep["heap"][idStr] = ["JAVA_LAMBDA", sam];
          optStep["heap_attrs"][idStr] = { type: objType || "lambda" };
        } else if (Array.isArray(heapObj as unknown)) {
          optStep["heap"][idStr] = heapObj;
        } else {
          const sourceFields = heapObj.fields ?? [];
          const fields = sourceFields.map((f) => [f.name, encodeValue(f.value, f.type)]);
          optStep["heap"][idStr] = ["INSTANCE", objType, ...fields];
          optStep["heap_attrs"][idStr] = {
            type: sourceFields.map((f) => f.type),
            final: sourceFields.map((f) => f.final ?? false),
          };
        }
      });
    }

    return optStep;
  });

  return {
    code: code,
    trace: optTrace,
    userlog: "",
    stdin: modernTrace.stdin ?? "",
  };
}
