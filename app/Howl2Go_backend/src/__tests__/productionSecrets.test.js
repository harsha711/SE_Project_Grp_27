import { describe, test, expect } from "@jest/globals";
import { spawn } from "node:child_process";
import net from "node:net";
import { once } from "node:events";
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

test("the server exits before connecting to the database when a secret is missing", async () => {
    const backend = path.join(path.dirname(fileURLToPath(import.meta.url)), "../..");
    // Stands in for MongoDB, so any connection attempt before the check is counted
    let connections = 0;
    const database = net.createServer((socket) => {
        connections += 1;
        socket.destroy();
    });
    database.listen(0, "127.0.0.1");
    await once(database, "listening");
    try {
        const child = spawn(process.execPath, ["src/server.js"], {
            cwd: backend,
            // Empty, not absent, so a local .env can't fill it in (dotenv never overrides a set variable)
            env: {
                PATH: process.env.PATH,
                NODE_ENV: "production",
                ...secrets,
                SESSION_SECRET: "",
                MONGODB_URI: `mongodb://127.0.0.1:${database.address().port}/startup-test`,
            },
            timeout: 20000,
        });
        let stderr = "";
        child.stderr.on("data", (chunk) => {
            stderr += chunk;
        });
        const [status] = await once(child, "exit");
        expect(stderr).toContain("Refusing to start in production without SESSION_SECRET");
        expect(status).toBe(1);
        expect(connections).toBe(0);
    } finally {
        database.close();
    }
});
