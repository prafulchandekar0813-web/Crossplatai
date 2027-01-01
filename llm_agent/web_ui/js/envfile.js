// Reads the text of a .env file: KEY=value lines, optional "export ", quotes, # comments. Returns what it understood and what it skipped.
export function parseEnv(text) {
  const vars = {}, skipped = [];
  String(text || "").replace(/^﻿/, "").split(/\r?\n/).forEach((raw, i) => {
    const line = raw.trim();
    if (!line || line.startsWith("#")) return;
    const m = line.match(/^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/);
    if (!m) { skipped.push(`line ${i + 1}: not NAME=value`); return; }
    let v = m[2];
    const q = v[0];
    if ((q === '"' || q === "'") && v.lastIndexOf(q) > 0) v = v.slice(1, v.lastIndexOf(q));
    else v = v.replace(/\s+#.*$/, "").trim();                                   // an unquoted value ends at " #"
    if (q === '"') v = v.replace(/\\n/g, "\n").replace(/\\"/g, '"');
    if (!/^[A-Z][A-Z0-9_]{0,63}$/.test(m[1])) { skipped.push(`${m[1]}: names use capital letters, digits and underscores`); return; }
    if (v === "") { skipped.push(`${m[1]}: no value`); return; }
    vars[m[1]] = v;
  });
  return { vars, skipped };
}
