/**
 * End-to-end: the web reset code against the TUI's simulated car
 * (tools/sim_bridge.py -> think_diag.sim), which runs the real CDCM firmware
 * in the PIC18 emulator plus a BMS model.  Skipped when the Python venv or
 * the CDCM firmware image isn't available.
 */
import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { afterEach, describe, expect, it } from "vitest";
import { Dbc, type DbcJson } from "../src/can/dbc";
import { hexBytes } from "../src/can/format";
import type { CanFrame } from "../src/can/trc";
import { carFaultState } from "../src/faults/carStatus";
import { ResetController } from "../src/faults/resets";
import dbcJson from "../src/generated/thinkcan.json";
import { SignalStore } from "../src/state/store";

const REPO = join(__dirname, "../..");
const PYTHON = join(REPO, ".venv/bin/python");
const available = existsSync(PYTHON) && existsSync(join(REPO, "cdcm/cdcm.hex"));

const dbc = new Dbc(dbcJson as DbcJson);

interface Car {
  store: SignalStore;
  resets: ResetController;
  sent: CanFrame[];
  proc: ChildProcessWithoutNullStreams;
  until(pred: () => boolean, ms?: number): Promise<void>;
  state(): ReturnType<typeof carFaultState>;
}

let car: Car | null = null;

async function startCar(healthy = false): Promise<Car> {
  const proc = spawn(PYTHON, [join(REPO, "web/tools/sim_bridge.py"), ...(healthy ? ["--healthy"] : [])], {
    cwd: REPO,
  });
  const store = new SignalStore(dbc);
  const sent: CanFrame[] = [];
  const resets = new ResetController({
    send: async (f) => {
      sent.push(f);
      proc.stdin.write(`${f.id.toString(16)} ${hexBytes(f.data).replace(/ /g, "")}\n`);
    },
    setTimeout: (fn, ms) => setTimeout(fn, ms),
    forget: (ids) => store.forget(ids),
  });
  let ready!: () => void;
  const isReady = new Promise<void>((r) => (ready = r));
  createInterface({ input: proc.stdout }).on("line", (line) => {
    if (line === "ready") return ready();
    const [id, hex] = line.split(" ");
    const frame = { id: parseInt(id, 16), data: Uint8Array.from(hex.match(/../g) ?? [], (b) => parseInt(b, 16)) };
    store.ingest(frame, performance.now());
    resets.onFrame(frame);
  });
  await isReady;
  const state = () => carFaultState(dbc, (id) => store.messages.get(id)?.data);
  const until = async (pred: () => boolean, ms = 4000) => {
    const end = Date.now() + ms;
    while (!pred()) {
      if (Date.now() > end) throw new Error("timed out");
      await new Promise((r) => setTimeout(r, 20));
    }
  };
  return { store, resets, sent, proc, until, state };
}

afterEach(() => {
  car?.proc.stdin.end();
  car?.proc.kill();
  car = null;
});

describe.skipIf(!available)("resets against the simulated car (real CDCM firmware)", () => {
  it("sees the latched car as in fault mode", async () => {
    car = await startCar();
    await car.until(() => car!.state().cdcmReasons.length === 3);
    const s = car.state();
    expect(s.faultMode).toBe(true);
    expect(s.needsBmsReset).toBe(true);
    expect(s.contactor?.code).toBe(43);
  });

  it("CDCM reset clears the latch and the BMS fault; fresh frames stay clear", async () => {
    car = await startCar();
    await car.until(() => car!.state().cdcmReasons.length === 3);
    car.resets.startCdcmReset();
    await car.until(() => car!.resets.cdcmStage === "done" || car!.resets.cdcmStage === "failed");
    expect(car.resets.cdcmStage).toBe("done");
    expect(car.sent.map((f) => f.id)).toEqual([0x776, 0x61e]);
    // Fresh 0x409/0x045/0x610 frames arrive and report a healthy car.
    await car.until(() => [0x409, 0x045, 0x610].every((id) => car!.store.messages.has(id)));
    await new Promise((r) => setTimeout(r, 600));
    const s = car.state();
    expect(s.cdcmReasons).toEqual([]);
    expect(s.faultMode).toBe(false);
    car.resets.checkCdcmRelatch(s.cdcmReasons);
    expect(car.resets.cdcmStage).toBe("done");
  });

  it("a BMS-only reset is acked, but the fault returns while the CDCM is still latched", async () => {
    car = await startCar();
    await car.until(() => car!.state().needsBmsReset);
    car.resets.startBmsReset();
    await car.until(() => car!.resets.bmsStage === "done" || car!.resets.bmsStage === "failed");
    expect(car.resets.bmsStage).toBe("done");
    await new Promise((r) => setTimeout(r, 800));
    expect(car.state().needsBmsReset).toBe(true); // matches test_bms_refaults_if_cdcm_still_latched
  });

  it("a healthy car is not in fault mode", async () => {
    car = await startCar(true);
    await car.until(() => car!.store.messages.has(0x610) && car!.store.messages.has(0x409));
    expect(car.state().faultMode).toBe(false);
  });
});
