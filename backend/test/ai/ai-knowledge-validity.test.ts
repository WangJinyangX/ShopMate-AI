import { DatabaseSync } from "node:sqlite";
import { createHash } from "node:crypto";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { sourcesStillValid } from "../../src/ai/ai-knowledge";

describe("terminal knowledge evidence across optional schemas", () => {
  let sql: DatabaseSync;
  beforeEach(() => {
    sql = new DatabaseSync(":memory:");
  });
  afterEach(() => {
    sql.close();
  });

  it("accepts an empty evidence list for an order action without any knowledge schema", () => {
    expect(sourcesStillValid(sql, [])).toBe(true);
  });

  it("validates a FAQ-only response without initializing document storage", () => {
    const faq = {
      id: "shipping",
      question: "When?",
      answer: "Tuesday",
      keywords: [],
      active: true,
    };
    sql.exec("CREATE TABLE biz_faqs(active INTEGER, data TEXT)");
    sql.prepare("INSERT INTO biz_faqs VALUES(1,?)").run(JSON.stringify(faq));
    const digest = createHash("sha256")
      .update(faq.question + "\0" + faq.answer)
      .digest("hex")
      .slice(0, 16);
    const source = {
      id: "faq:" + faq.id + ":" + digest,
      title: faq.question,
      text: faq.answer,
    };
    expect(sourcesStillValid(sql, [source])).toBe(true);
    sql.exec("UPDATE biz_faqs SET active=0");
    expect(sourcesStillValid(sql, [source])).toBe(false);
    expect(
      sql
        .prepare(
          "SELECT name FROM sqlite_schema WHERE name='ai_knowledge_chunks'",
        )
        .get(),
    ).toBeUndefined();
  });

  const chunk = {
    id: "chunk",
    documentId: "policy",
    version: 7,
    title: "Returns",
    text: "Synthetic term.",
  };
  function publish() {
    sql.exec(`CREATE TABLE ai_documents (id TEXT, published_version INTEGER);
      CREATE TABLE ai_knowledge_chunks (id TEXT, document_id TEXT, version INTEGER);
      INSERT INTO ai_documents VALUES ('policy',7);
      INSERT INTO ai_knowledge_chunks VALUES ('chunk','policy',7)`);
  }

  it("accepts a chunk belonging to the currently published document version", () => {
    publish();
    expect(sourcesStillValid(sql, [chunk])).toBe(true);
  });
  it("rejects a cited chunk after replacement or withdrawal, even when the chunk remains", () => {
    publish();
    sql.exec("UPDATE ai_documents SET published_version=8 WHERE id='policy'");
    expect(sourcesStillValid(sql, [chunk])).toBe(false);
    sql.exec(
      "UPDATE ai_documents SET published_version=NULL WHERE id='policy'",
    );
    expect(sourcesStillValid(sql, [chunk])).toBe(false);
  });
});
