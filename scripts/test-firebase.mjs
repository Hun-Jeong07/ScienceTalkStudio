import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync } from "node:fs";
import { randomUUID } from "node:crypto";
import path from "node:path";
const root = process.cwd();
if (
  !process.env.FIRESTORE_EMULATOR_HOST ||
  !process.env.FIREBASE_AUTH_EMULATOR_HOST
)
  throw new Error("firebase emulators:exec 안에서 실행하세요.");
let result = spawnSync(
  process.execPath,
  ["--test", "firebase/tests/rules.test.mjs"],
  { stdio: "inherit" },
);
if (result.status !== 0) process.exit(result.status || 1);
const local = path.join(
  root,
  ".venv",
  process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
);
mkdirSync(path.join(root, ".local-emulator"), { recursive: true });
result = spawnSync(
  existsSync(local) ? local : "python",
  [
    "-m",
    "pytest",
    "tests/test_firebase_emulator.py",
    "-q",
    "-p",
    "no:cacheprovider",
    "--basetemp",
    path.join(root, ".local-emulator", randomUUID()),
  ],
  {
    cwd: path.join(root, "backend"),
    stdio: "inherit",
    env: { ...process.env, RUN_FIREBASE_EMULATOR_TESTS: "1" },
  },
);
if (result.error) throw result.error;
process.exit(result.status ?? 1);
