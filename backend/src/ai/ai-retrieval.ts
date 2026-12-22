export function tokenize(value: string): string {
  // Intl word boundaries retain Chinese words; bigrams improve name/partial phrase recall.
  const segments = [
    ...new Intl.Segmenter("zh", { granularity: "word" }).segment(
      value.toLowerCase(),
    ),
  ]
    .filter((s) => s.isWordLike)
    .map((s) => s.segment);
  for (const run of value.match(/[\p{Script=Han}]{2,}/gu) ?? [])
    for (let i = 0; i < run.length - 1; i++) segments.push(run.slice(i, i + 2));
  return [...new Set(segments)]
    .map((s) => s.replace(/[^\p{L}\p{N}]/gu, ""))
    .filter(Boolean)
    .join(" ");
}

export function cosineRank(
  query: number[],
  rows: { id: string; vector: Uint8Array }[],
) {
  const norm = Math.sqrt(query.reduce((n, v) => n + v * v, 0));
  return rows
    .flatMap((row) => {
      if (row.vector.byteLength !== query.length * 4) return [];
      // IPC buffers may be unaligned; a copy gives a safe Float32Array backing store.
      const vector = new Float32Array(new Uint8Array(row.vector).buffer);
      let dot = 0,
        length = 0;
      for (let i = 0; i < query.length; i++) {
        dot += query[i]! * vector[i]!;
        length += vector[i]! ** 2;
      }
      const score = dot / (norm * Math.sqrt(length));
      return Number.isFinite(score) ? [{ id: row.id, score }] : [];
    })
    .sort((a, b) => b.score - a.score)
    .slice(0, 20);
}

export function mergeCosineRanks(
  previous: { id: string; score: number }[],
  batch: { id: string; score: number }[],
) {
  return [...previous, ...batch]
    .sort((a, b) => b.score - a.score || a.id.localeCompare(b.id))
    .slice(0, 20);
}
