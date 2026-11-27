export interface FlatCell {
  text: string;
  header: boolean;
}

/** Strict, bounded flat table grammar. Attributes are never rendered. */
export function parseFlatTable(source: string): FlatCell[][] | null {
  const table = /^<table\b[^>]*>([\s\S]*)<\/table\s*>$/i.exec(source);
  if (!table || /<\/?table\b/i.test(table[1])) return null;
  const rows: FlatCell[][] = [];
  let rest = table[1].trim();
  while (rest) {
    const row = /^<tr\b[^>]*>([\s\S]*?)<\/tr\s*>/i.exec(rest);
    if (!row || rows.length >= 256) return null;
    const cells: FlatCell[] = [];
    let inner = row[1].trim();
    while (inner) {
      const cell = /^<(td|th)\b([^>]*)>([\s\S]*?)<\/\1\s*>/i.exec(inner);
      if (!cell || cells.length >= 256 || /\b(?:rowspan|colspan)\s*=/i.test(cell[2]) || /<\/?(?:tr|td|th)\b/i.test(cell[3])) return null;
      cells.push({ text: cell[3], header: cell[1].toLowerCase() === "th" });
      inner = inner.slice(cell[0].length).trim();
    }
    if (!cells.length || (rows.length && cells.length !== rows[0].length)) return null;
    rows.push(cells);
    rest = rest.slice(row[0].length).trim();
  }
  return rows.length ? rows : null;
}
