import { describe, test, expect } from "@jest/globals";
import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { missingProductionSecrets } from "../config/env.js";

const secrets = { JWT_SECRET: "a", JWT_REFRESH_SECRET: "b", SESSION_SECRET: "c" };

describe("missingProductionSecrets", () => {
    test("names each missing or blank secret in production", () => {
        expect(missingProductionSecrets({ NODE_ENV: "production", ...secrets })).toEqual([]);
        expect(missingProductionSecrets({ NODE_ENV: "production" })).toEqual(Object.keys(secrets));
        for (const key of Object.keys(secrets)) {
            expect(missingProductionSecrets({ NODE_ENV: "production", ...secrets, [key]: undefined })).toEqual([key]);
            expect(missingProductionSecrets({ NODE_ENV: "production", ...secrets, [key]: "  " })).toEqual([key]);
        }
    });

    test("leaves the fallbacks alone outside production", () => {
        for (const NODE_ENV of ["development", "test", undefined]) {
            expect(missingProductionSecrets({ NODE_ENV })).toEqual([]);
        }
    });
});

test("the server exits before connecting to the database when a secret is missing", () => {
    const backend = path.join(path.dirname(fileURLToPath(import.meta.url)), "../..");
    // Empty values, not absent ones, so a local .env can't fill them in (dotenv never overrides a set variable)
    const { status, stderr } = spawnSync(process.execPath, ["src/server.js"], {
        cwd: backend,
        env: { PATH: process.env.PATH, NODE_ENV: "production", ...secrets, SESSION_SECRET: "", MONGODB_URI: "" },
        encoding: "utf8",
        timeout: 20000,
    });
    expect(stderr).toContain("Refusing to start in production without SESSION_SECRET");
    expect(status).toBe(1);
});
