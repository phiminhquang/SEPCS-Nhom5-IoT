import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
const available = spawnSync("g++", ["--version"]).status === 0;
test(
  "native firmware protocol prevents duplicate and pre-reboot command execution",
  { skip: !available },
  () => {
    const dir = mkdtempSync(join(tmpdir(), "sepcs-cpp-"));
    try {
      const binary = join(
        dir,
        process.platform === "win32" ? "protocol.exe" : "protocol",
      );
      execFileSync("g++", [
        "-std=c++11",
        "-Wall",
        "-Wextra",
        "-Werror",
        fileURLToPath(
          new URL("../firmware/command_protocol.cpp", import.meta.url),
        ),
        "-o",
        binary,
      ]);
      assert.equal(execFileSync(binary, { encoding: "utf8" }), "");
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  },
);

test("gateway and slave wire structures stay identical and ACK frames fit ESP-NOW", async () => {
  const { readFile, readdir } = await import("node:fs/promises");
  // Sketch da tach module (21/12): doc file .ino chinh + moi tab .ino theo thu tu Arduino ghep
  const readSketch = async (dir, main) => {
    const base = new URL(`../../firmware/${dir}/`, import.meta.url);
    const tabs = (await readdir(base))
      .filter((f) => f.endsWith(".ino") && f !== main)
      .sort();
    const parts = [];
    for (const f of [main, ...tabs]) parts.push(await readFile(new URL(f, base), "utf8"));
    return parts.join("\n");
  };
  const board = await readSketch("esp32/esp_slave", "esp_slave.ino"),
    master = await readSketch("esp8266/esp_master", "esp_master.ino");
  for (const name of [
    "SepcsEspNowStatus",
    "SepcsEspNowCmd",
    "SepcsSlotCompact",
  ]) {
    const extract = (s) =>
      s
        .match(
          new RegExp(
            "struct __attribute__\\(\\(packed\\)\\) " +
              name +
              " \\{([\\s\\S]*?)\\};",
          ),
        )[1]
        .replace(/\/\/[^\n]*/g, "")
        .replace(/\s+/g, "");
    assert.equal(extract(board), extract(master));
  }
  const id = "11111111-1111-4111-8111-111111111111",
    boot = "a".repeat(32),
    seq = 9007199254740991;
  for (const body of [
    {
      slotId: "A01",
      pillarState: "CHARGING",
      targetBootId: boot,
      commandSeq: seq,
      commandId: id,
    },
    { ackRequest: id, targetBootId: boot, commandSeq: seq },
    {
      protocolVersion: 3,
      commandId: id,
      deviceBootId: boot,
      commandSeq: seq,
      status: "BOOT_MISMATCH",
    },
  ])
    assert.ok(Buffer.byteLength(JSON.stringify(body)) <= 200);
});

test("Arduino sketches carry their local protocol header for standalone compilation", async () => {
  const { readFile } = await import("node:fs/promises");
  const canonical = await readFile(
    new URL("../../firmware/shared/CommandProtocol.h", import.meta.url),
    "utf8",
  );
  for (const name of ["esp32/esp_slave", "demo"])
    assert.equal(
      (
        await readFile(
          new URL(`../../firmware/${name}/CommandProtocol.h`, import.meta.url),
          "utf8",
        )
      ).replace(/\r\n/g, "\n"),
      canonical.replace(/\r\n/g, "\n"),
    );
});

test("MQ-2 gas filter: clean-air baseline is not a fault and readings are never frozen", async () => {
  const { readFile } = await import("node:fs/promises");
  const base = "../../firmware/esp32/esp_slave/";
  const main = await readFile(new URL(base + "esp_slave.ino", import.meta.url), "utf8");
  const serial = await readFile(new URL(base + "s12_ds18b20_serial.ino", import.meta.url), "utf8");
  // 22/12: MQ-2 khong khi sach chi 0..77 ADC -> bo quy tac "thap = roi day" cua MQ-135
  assert.doesNotMatch(main + serial, /GAS_DISCONNECT_RAW/);
  const fn = serial.slice(serial.indexOf("int updateGasFiltered(int raw)"));
  const body = fn.slice(0, fn.indexOf("\n}\n"));
  assert.match(body, /const bool bad = \(gasSpreadLast > GAS_UNSTABLE_SPREAD\);/);
  // Gia tri do that luon vao bo trung vi (truoc: bo qua lan doc xau -> giu cung 1110 ADC)
  assert.match(body, /\n\s*gasHist\[gasHistIdx\] = raw;/);
  assert.doesNotMatch(body, /if \(!bad\)\s*\{\s*gasHist/);
  assert.doesNotMatch(main + serial, /MQ-135 \(D36\)|"  MQ-135 D/);
});
