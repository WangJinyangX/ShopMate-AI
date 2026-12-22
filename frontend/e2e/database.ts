import { resolve } from "node:path";

// The server and all fixtures must open the same disposable SQLite database.
export const testDatabasePath = resolve(
  process.env.PLAYWRIGHT_DATABASE_PATH || "../backend/.e2e/shopmate.sqlite",
);
