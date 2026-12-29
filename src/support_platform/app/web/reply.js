// Shows a reply the way it was meant: tables, lists, bold text, and a number
// for each source that opens the shop's own article.
//
// The text comes from an AI, so it is never used as HTML. We build every
// element ourselves and only ever put plain text inside. Links are shown as
// text: a customer should not click an address that an AI wrote.

function showReply(text, sources) {
  const box = make("div", "m rich"), list = make("div", "sources"), open = [];
  sources.forEach((s, i) => {
    const d = make("details"), head = make("summary");
    head.append(make("b", "", i + 1), s.title, s.place && !s.title.toLowerCase().includes(s.place.toLowerCase()) ? `, ${s.place.toLowerCase()}` : "");
    const words = make("div", "article rich"); write(words, s.text, [], []); d.append(head, words); list.append(d); open.push(d);
  });
  write(box, text, sources, open);
  const shown = sources.filter(s => s.picture).slice(0, 2);
  if (shown.length) { const row = make("div", "pictures"); row.append(...shown.map(s => picture(s.picture, "", s.text))); box.append(row); }
  if (sources.length) { list.prepend(sources.length > 1 ? "Sources" : "Source"); box.append(list); }
  return box;
}

// A picture from the document. It opens only for people who may see that document,
// so the page first asks for its address.
function picture(path, query, words) {
  const img = make("img"); img.alt = words; img.loading = "lazy";
  api(`/v1/pictures/${path}?${query.slice(1)}`).then(d => img.src = d.url).catch(() => img.remove()); return img;
}

// Our own small Markdown: paragraphs, headings, lists and tables.
function write(box, text, sources, open) {
  const words = (into, line) => inline(into, line, sources, open);
  const lines = text.split("\n"), bullet = /^\s*[-*•]\s+/, number = /^\s*(\d+)[.)]\s+/, heading = /^#{1,6}\s+/;
  const divider = l => l !== undefined && l.includes("-") && l.includes("|") && /^[\s|:-]+$/.test(l);
  const table = i => lines[i].includes("|") && divider(lines[i + 1]);
  for (let i = 0; i < lines.length;) {
    if (!lines[i].trim()) { i++; continue; }
    if (table(i)) {
      const t = make("table"), wide = make("div", "wide"), row = (tag, l) => {
        const tr = make("tr"); cells(l).forEach(c => { const x = make(tag); words(x, c); tr.append(x); }); t.append(tr); };
      row("th", lines[i]);
      for (i += 2; i < lines.length && lines[i].includes("|"); i++) row("td", lines[i]);
      wide.append(t); box.append(wide);
    } else if (bullet.test(lines[i]) || number.test(lines[i])) {
      const kind = bullet.test(lines[i]) ? bullet : number, l = make(kind === bullet ? "ul" : "ol");
      if (kind === number) l.start = lines[i].match(number)[1];
      for (; i < lines.length && kind.test(lines[i]); i++) { const li = make("li"); words(li, lines[i].replace(kind, "")); l.append(li); }
      box.append(l);
    } else if (heading.test(lines[i])) {
      const p = make("p"), b = make("strong"); words(b, lines[i++].replace(heading, "")); p.append(b); box.append(p);
    } else {
      const p = make("p");
      for (let first = true; i < lines.length && lines[i].trim() && !(table(i) || bullet.test(lines[i]) || number.test(lines[i]) || heading.test(lines[i])); first = false) {
        if (!first) p.append(make("br")); words(p, lines[i++]); }
      box.append(p);
    }
  }
}

function inline(into, line, sources, open) {
  let at = 0;
  for (const m of line.matchAll(/\*\*(.+?)\*\*|`([^`]+)`|\[([^\[\]]+)\](\([^()\s]+\))?/g)) {
    into.append(line.slice(at, m.index)); at = m.index + m[0].length;
    const n = sources.findIndex(s => s.title === m[3]);
    if (m[1]) { const b = make("strong"); inline(b, m[1], sources, open); into.append(b); }
    else if (m[2]) into.append(make("code", "", m[2]));
    else if (n < 0) into.append(m[4] ? m[3] : m[0]);
    else {
      const b = make("button", "cite", n + 1); b.type = "button"; b.title = m[3]; b.setAttribute("aria-label", `Source ${n + 1}: ${m[3]}`);
      b.onclick = () => { open[n].open = true; open[n].scrollIntoView({block: "nearest"}); open[n].firstChild.focus(); };
      const end = line.slice(at).match(/^\s*[.,;:!?)]+/);              // keep a full stop next to its number
      if (end) { const both = make("span", "keep"); both.append(b, end[0].trim()); into.append(both); at += end[0].length; }
      else into.append(b);
    }
  }
  into.append(line.slice(at));
}

const cells = line => line.trim().replace(/^\||\|$/g, "").split("|").map(c => c.trim());
function make(tag, cls, text) {
  const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e;
}
