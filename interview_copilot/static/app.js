"use strict";

const $ = (id) => document.getElementById(id);
const el = (tag, klasse, text) => {
  const node = document.createElement(tag);
  if (klasse) node.className = klasse;
  if (text !== undefined) node.textContent = text;
  return node;
};

let socket, zustand = {}, sitzung = null;
let fragenIndex = -1;          // welcher Vorschlag gerade gezeigt wird
let fallWahl = null;           // von Hand gewählter Fall, sonst der aktive
let bekannt = new Map();       // Schritt-id -> Text, um Neues zu markieren
const vorschau = {};
const hinweise = new Map();
let letzterTonGegenueber = 0;

// --- Verbindung ---

function verbinden() {
  socket = new WebSocket(`ws://${location.host}/ws`);
  socket.onopen = () => hinweis("verbindung", null);
  socket.onmessage = (event) => empfangen(JSON.parse(event.data));
  socket.onclose = () => {
    hinweis("verbindung", "Verbindung zum Programm unterbrochen.");
    setTimeout(verbinden, 1000);
  };
}

const senden = (typ, daten = {}) => {
  if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ typ, ...daten }));
};

function empfangen(n) {
  // Nachzügler einer beendeten Sitzung, während schon die Startseite offen ist.
  if (!sitzung && !["zustand", "startfehler", "hinweis"].includes(n.typ)) return;
  switch (n.typ) {
    case "zustand": return uebernehmen(n);
    case "zeile": sitzung.zeilen.push(n.zeile); vorschau[n.zeile.sprecher] = ""; return zeichneTranskript();
    case "vorschau": vorschau[n.sprecher] = n.text; return zeichneTranskript();
    case "pegel": return pegel(n.werte);
    case "hinweis": return hinweis(n.quelle, n.text);
    case "frage_laeuft": hinweis("frage", null); return $("fragen").classList.add("laeuft");
    case "frage": sitzung.fragen.push(n.fragen); fragenIndex = sitzung.fragen.length - 1; return zeichneFragen(n.fragen);
    case "fragefehler": $("fragen").classList.remove("laeuft"); return hinweis("frage", n.text);
    case "fall_laeuft": hinweis("fall", null); $("fall-knopf").disabled = true; return;
    case "fall": sitzung.fallbild = n.fallbild; knoepfe(); return zeichneFall(true);
    case "fallfehler": knoepfe(); return hinweis("fall", n.text);
    case "startfehler": $("startfehler").textContent = n.text; $("los").disabled = false; return;
    case "ende": zustand.laeuft = false; knoepfe(); return hinweis("ende", `Gespeichert in ${n.ordner}`);
  }
}

function uebernehmen(n) {
  zustand = n;
  sitzung = n.sitzung;
  hinweise.delete("ende");
  fallWahl = null;
  bekannt = new Map();
  for (const wer of Object.keys(vorschau)) delete vorschau[wer];
  if (!sitzung) {
    document.body.dataset.ansicht = "start";
    $("los").disabled = false;
    $("zustimmung").checked = false;
    return startseite();
  }
  document.body.dataset.ansicht = "live";
  $("titel").textContent = sitzung.kuerzel;
  knoepfe();
  letzterTonGegenueber = Date.now();
  fragenIndex = sitzung.fragen.length - 1;
  zeichneFragen(sitzung.fragen[fragenIndex]);
  zeichneTranskript();
  zeichneFall(false);
}

// --- Startseite ---

async function startseite() {
  const ohneTon = zustand.demo || zustand.datei;
  $("geraete").hidden = ohneTon;
  $("zustimmungsfeld").hidden = zustand.demo;
  $("startart").hidden = !ohneTon;
  $("startart").textContent = zustand.demo ? "Demo mit einem erfundenen Gespräch." : "Der Ton kommt aus einer Datei.";
  $("problem").textContent = zustand.problem ? `Nur Transkript, ohne Fragen und Prozessbild: ${zustand.problem}` : "";
  if (zustand.leitfaden) $("leitfadenname").textContent = zustand.leitfaden;
  if (ohneTon) return;
  const antwort = await (await fetch("/geraete")).json();
  if (antwort.fehler) return void ($("startfehler").textContent = antwort.fehler);
  fuellen($("mikrofon"), antwort.mikrofone, "mikrofon");
  fuellen($("ausgabe"), antwort.ausgaben, "ausgabe");
}

function fuellen(select, geraete, merkname) {
  const gemerkt = localStorage.getItem(merkname);
  const wahl = geraete.find((g) => g.id === gemerkt) || geraete.find((g) => g.standard);
  select.replaceChildren(...geraete.map((g) => new Option(g.name, g.id, false, g === wahl)));
  select.onchange = () => localStorage.setItem(merkname, select.value);
}

$("leitfadenwahl").onclick = () => $("leitfaden").click();
$("leitfaden").onchange = async (event) => {
  const datei = event.target.files[0];
  if (!datei) return;
  const daten = new FormData();
  daten.append("datei", datei);
  const antwort = await (await fetch("/leitfaden", { method: "POST", body: daten })).json();
  $("startfehler").textContent = antwort.fehler || "";
  if (antwort.name) $("leitfadenname").textContent = antwort.name;
};

$("start").onsubmit = (event) => {
  event.preventDefault();
  const zustimmung = zustand.demo || $("zustimmung").checked;
  if (!zustimmung) {
    $("startfehler").textContent = "Bitte zuerst die Zustimmung einholen und den Haken setzen.";
    return;
  }
  $("startfehler").textContent = "";
  $("los").disabled = true;
  senden("start", { kuerzel: $("kuerzel").value, mikrofon: $("mikrofon").value, ausgabe: $("ausgabe").value, zustimmung });
};

// --- Kopfzeile ---

function hinweis(quelle, text) {
  if (text) hinweise.set(quelle, text); else hinweise.delete(quelle);
  $("hinweis").textContent = hinweise.get("ende") || [...hinweise.values()].at(-1) || "";
}

function pegel(werte) {
  const balken = { "Ich": $("pegel-ich"), "Gegenüber": $("pegel-gegen") };
  for (const [wer, wert] of Object.entries(werte)) {
    balken[wer].style.setProperty("--wert", `${Math.min(100, Math.sqrt(wert) * 220)}%`);
    if (wer === "Gegenüber" && wert > 0.003) letzterTonGegenueber = Date.now();
  }
}

setInterval(() => {
  if (!sitzung || !zustand.laeuft) return;
  const s = Math.max(0, Math.floor((Date.now() - sitzung.beginn) / 1000));
  $("uhr").textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  const stumm = !zustand.demo && Date.now() - letzterTonGegenueber > 45000;
  hinweis("stille", stumm ? "Seit 45 Sekunden kein Ton vom Gegenüber. Stimmt das gewählte Ausgabegerät?" : null);
}, 1000);

function knoepfe() {
  $("fragen-knopf").disabled = $("fall-knopf").disabled = !zustand.laeuft;
  $("stopp").textContent = zustand.laeuft ? "Beenden" : "Neues Interview";
}

let beendenSicher = 0;
$("stopp").onclick = () => {
  if (!zustand.laeuft) return senden("neu");
  if (Date.now() - beendenSicher < 4000) return senden("stopp");
  beendenSicher = Date.now();
  $("stopp").textContent = "Wirklich beenden?";
  setTimeout(knoepfe, 4000);
};

// --- Fragen ---

function zeichneFragen(fragen) {
  const box = $("fragen");
  box.classList.remove("laeuft");
  $("zurueck").disabled = fragenIndex <= 0;
  if (!fragen) {
    return box.replaceChildren(el("p", "leer", "Drück den Knopf, wenn du eine Frage brauchst. Bis dahin bleibt es hier ruhig."));
  }
  const teile = [];
  fragen.slice(0, 2).forEach((f, i) => {
    teile.push(el("p", i ? "zweite" : "erste", f.frage));
    if (f.grund) {
      const grund = el("p", "grund");
      grund.append(el("b", "", f.art), ` ${f.grund}`);
      teile.push(grund);
    }
  });
  box.replaceChildren(...teile);
}

$("fragen-knopf").onclick = () => senden("frage");
$("fall-knopf").onclick = () => senden("fall");
$("zurueck").onclick = () => zeichneFragen(sitzung.fragen[--fragenIndex]);
// Unter Windows fängt das Programm diese Tasten systemweit ab, sonst gelten sie nur hier im Fenster.
document.addEventListener("keydown", (event) => {
  if (!event.ctrlKey || !event.altKey || event.repeat || !zustand.laeuft) return;
  if (event.code === "KeyF") senden("frage");
  if (event.code === "KeyV") senden("fall");
});

// --- Transkript ---

let belegZeilen = new Set();

function zeichneTranskript() {
  const bereich = document.querySelector(".transkript");
  const amEnde = bereich.scrollHeight - bereich.scrollTop - bereich.clientHeight < 80;
  const bloecke = [];
  const anhaengen = (sprecher, zeit, inhalt) => {
    let block = bloecke.at(-1);
    if (!block || block.sprecher !== sprecher) {
      const node = el("p", sprecher === "Ich" ? "block ich" : "block");
      node.append(el("b", "", zeit ? `${sprecher}, ${zeit}` : sprecher));
      bloecke.push(block = { sprecher, node });
    }
    block.node.append(inhalt, " ");
  };
  for (const zeile of sitzung.zeilen) {
    const span = el("span", belegZeilen.has(zeile.nr) ? "beleg" : "", zeile.text);
    anhaengen(zeile.sprecher, zeile.zeit, span);
  }
  for (const [sprecher, text] of Object.entries(vorschau)) {
    if (text) anhaengen(sprecher, "", el("span", "vorschau", text));
  }
  $("zeilen").replaceChildren(...bloecke.map((b) => b.node));
  if (amEnde) bereich.scrollTop = bereich.scrollHeight;
}

/** Hebt die Transkriptstellen hervor; ein zweiter Klick auf dieselbe Karte führt zurück ans Ende. */
function zeigeBeleg(nummern) {
  const schon = nummern.length === belegZeilen.size && nummern.every((nr) => belegZeilen.has(nr));
  belegZeilen = new Set(schon ? [] : nummern);
  zeichneTranskript();
  const bereich = document.querySelector(".transkript");
  if (schon) bereich.scrollTop = bereich.scrollHeight;
  else document.querySelector(".beleg")?.scrollIntoView({ block: "center" });
}

// --- Prozessbild ---

/** Spalte je Schritt = längster Weg vom Anfang; Rücksprünge zählen nicht mit. */
function spalten(schritte) {
  const position = new Map(schritte.map((s, i) => [s.id, i]));
  const spalte = new Map(schritte.map((s) => [s.id, 0]));
  schritte.forEach((s, i) => {
    for (const { nach } of s.weiter) {
      if (position.get(nach) > i) spalte.set(nach, Math.max(spalte.get(nach), spalte.get(s.id) + 1));
    }
  });
  return spalte;
}

function zeichneFall(neuesMarkieren) {
  const faelle = sitzung.fallbild?.faelle || [];
  const fall = faelle.find((f) => f.id === fallWahl) || faelle.find((f) => f.id === sitzung.fallbild.aktiver_fall) || faelle[0];
  if (!fall) {
    $("reiter").replaceChildren(el("p", "", "Hier entsteht das Prozessbild, sobald ein konkreter Fall geschildert wird."));
    $("bild").replaceChildren();
    $("stand").replaceChildren();
    return;
  }

  const kopf = faelle.length > 1
    ? faelle.map((f) => {
        const knopf = el("button", "", f.titel);
        knopf.setAttribute("aria-pressed", f === fall);
        knopf.onclick = () => { fallWahl = f.id; zeichneFall(false); };
        return knopf;
      })
    : [el("h2", "", fall.titel)];
  $("reiter").replaceChildren(...kopf, el("p", "", fall.kurz));

  // Reihenfolge der Spuren: Mensch oben, sonst nach erstem Auftreten.
  const akteure = [...new Set(fall.schritte.map((s) => s.akteur))].sort((a, b) => (b === "Mensch") - (a === "Mensch"));
  const spalte = spalten(fall.schritte);
  const bild = $("bild");
  // Vor Spalten mit beschrifteten Pfeilen ist der Zwischenraum breiter, damit der Text hineinpasst.
  const luecken = new Array(Math.max(...spalte.values()) + 1).fill(36);
  luecken[0] = 10;
  for (const s of fall.schritte) {
    for (const { nach, bedingung } of s.weiter) {
      if (bedingung && spalte.get(nach) > spalte.get(s.id)) luecken[spalte.get(nach)] = 104;
    }
  }
  const platz = bild.parentElement.clientWidth - 50 - luecken.reduce((a, b) => a + b, 0);
  const breite = Math.min(210, Math.max(132, Math.floor(platz / luecken.length)));
  bild.style.gridTemplateColumns = luecken.map((l) => `${l + breite}px`).join(" ") + " minmax(10px, 1fr)";
  bild.style.setProperty("--breite", `${breite}px`);
  const knoten = new Map();
  const kinder = [];
  let reihe = 1;
  akteure.forEach((akteur, nr) => {
    const belegt = new Map();
    const eigene = fall.schritte.filter((s) => s.akteur === akteur);
    const start = reihe;
    for (const s of eigene) {
      const c = spalte.get(s.id);
      const versatz = belegt.get(c) || 0;
      belegt.set(c, versatz + 1);
      const karte = el("div", s.belegt ? "schritt" : "schritt luecke", s.text);
      if (s.system) karte.append(el("small", "", s.system));
      if (s.etikett) karte.append(el("b", "", s.etikett));
      if (neuesMarkieren && bekannt.size && bekannt.get(fall.id + s.id) !== s.text) karte.classList.add("neu");
      if (s.zeilen.length) {
        karte.tabIndex = 0;
        karte.role = "button";
        karte.title = "Stelle im Transkript zeigen";
        karte.onclick = () => zeigeBeleg(s.zeilen);
        karte.onkeydown = (event) => { if (event.key === "Enter") zeigeBeleg(s.zeilen); };
      }
      karte.style.gridColumn = c + 1;
      karte.style.gridRow = start + 1 + versatz;
      knoten.set(s.id, karte);
      kinder.push(karte);
    }
    const hoehe = Math.max(...belegt.values()) + 1; // eine Zeile für den Namen der Spur
    const spur = el("div", "spur");
    spur.style.cssText = `grid-row: ${start} / span ${hoehe}; background: var(--spur-${nr % 4})`;
    const name = el("div", "spurname", akteur);
    name.style.cssText = `grid-column: 1; grid-row: ${start}; color: var(--spur-${nr % 4}-tinte)`;
    kinder.unshift(spur);
    kinder.push(name);
    reihe += hoehe;
  });
  bild.replaceChildren(...kinder);
  zeichnePfeile(bild, fall.schritte, knoten);
  bekannt = new Map(faelle.flatMap((f) => f.schritte.map((s) => [f.id + s.id, s.text])));

  const offen = el("div");
  if (fall.offen.length) {
    offen.append(el("h3", "", "Noch unklar"), liste(fall.offen.map((text) => ({ name: text, stand: "offen", inhalt: "" }))));
  }
  const pflicht = el("div");
  if (fall.pflichtinfos?.length) pflicht.append(el("h3", "", "Muss ich wissen"), liste(fall.pflichtinfos));
  $("stand").replaceChildren(offen, pflicht);
}

function liste(punkte) {
  const ul = el("ul");
  for (const p of punkte) {
    const li = el("li", p.stand, p.name);
    if (p.inhalt) li.append(" ", el("span", "", p.inhalt));
    ul.append(li);
  }
  return ul;
}

function zeichnePfeile(bild, schritte, knoten) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "pfeile");
  svg.innerHTML = '<defs><marker id="spitze" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0 8 4 0 8z"/></marker></defs>';
  const schilder = [];
  for (const s of schritte) {
    for (const { nach, bedingung } of s.weiter) {
      const a = knoten.get(s.id), b = knoten.get(nach);
      if (!a || !b || a === b) continue;
      const x1 = a.offsetLeft + a.offsetWidth, y1 = a.offsetTop + a.offsetHeight / 2;
      const x2 = b.offsetLeft, y2 = b.offsetTop + b.offsetHeight / 2;
      let d, mx, my;
      if (x2 > x1) {
        // Kurve liegt ganz im Zwischenraum vor dem Ziel, davor geht es gerade.
        const raum = bedingung ? 104 : 36;
        const knick = x2 - raum;
        d = `M${x1} ${y1} H${knick} C${x2 - raum / 2} ${y1} ${x2 - raum / 2} ${y2} ${x2 - 8} ${y2} H${x2 - 1}`;
        mx = x2 - raum / 2 - 2; my = (y1 + y2) / 2;
      } else {
        // Ruecksprung: unten herum.
        const ax = a.offsetLeft + a.offsetWidth / 2, bx = b.offsetLeft + b.offsetWidth / 2;
        const ay = a.offsetTop + a.offsetHeight, by = b.offsetTop + b.offsetHeight;
        const tief = Math.max(ay, by) + 26;
        d = `M${ax} ${ay} C${ax} ${tief} ${bx} ${tief} ${bx} ${by + 1}`;
        mx = (ax + bx) / 2; my = tief - 6;
      }
      const pfad = document.createElementNS("http://www.w3.org/2000/svg", "path");
      pfad.setAttribute("d", d);
      pfad.setAttribute("marker-end", "url(#spitze)");
      svg.append(pfad);
      if (bedingung) {
        const schild = el("div", "bedingung", bedingung);
        schild.style.left = `${mx}px`;
        schild.style.top = `${my}px`;
        schilder.push(schild);
      }
    }
  }
  bild.append(svg, ...schilder);
}

window.addEventListener("resize", () => sitzung && zeichneFall(false));

verbinden();
